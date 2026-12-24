"""One authenticated Profile read port shared by API and Supervisor integrations.

Regular DB reads preserve the legacy nested return shape. Snapshot reads use the
existing ProfileResult envelope, preserve requested fields, and never mutate
actual user profiles. A snapshot record may be written by the existing DB service.
"""
from copy import deepcopy
from typing import Any, Callable
from uuid import UUID

from agent.supervisor.services.profile_fields import validate_read_fields
from agent.supervisor.engine.contracts import SupervisorContractError

CONTRACT_FIELDS = frozenset({
    "financial_profile.holdings", "financial_profile.liabilities",
    "financial_profile.policy_benefits",
})


def _confirmed_fields(raw: Any, paths: list[str], *, omitted_is_missing: bool) -> dict:
    if not isinstance(raw, dict) or set(raw) - {"basic_profile", "financial_profile"}:
        raise SupervisorContractError("Invalid authenticated profile read shape")
    result = {}
    for path in paths:
        domain, field = path.split(".", 1)
        values = raw.get(domain, {})
        if not isinstance(values, dict):
            raise SupervisorContractError("Invalid authenticated profile read domain")
        if field in values:
            result.setdefault(domain, {})[field] = deepcopy(values[field])
        elif omitted_is_missing and domain not in raw:
            # Existing get_profile_fields omits the entire unregistered row.
            result.setdefault(domain, {})[field] = None
        else:
            raise SupervisorContractError("Authenticated profile read omitted a requested field")
    return result


def _merge(left: dict, right: dict) -> dict:
    out = deepcopy(left)
    for domain, values in right.items():
        target = out.setdefault(domain, {})
        if any(key in target and target[key] != value for key, value in values.items()):
            raise SupervisorContractError("Conflicting profile read fields")
        target.update(deepcopy(values))
    return out


def build_profile_reader(service: Any) -> Callable[[list[str]], dict]:
    # The session is request-local: the authenticated integration creates this
    # reader once per request, so repeated reads cannot cross users or turns.
    session = None
    begin = getattr(service, "begin_read_session", None)
    if callable(begin):
        candidate = begin()
        if (
            candidate.__class__.__name__ == "ProfileReadSession"
            and candidate.__class__.__module__ == "agent.profile.profile_db_service"
        ):
            session = candidate

    def regular_read(paths: list[str]) -> dict:
        return (session.get_profile_fields(paths) if session is not None
                else service.get_profile_fields(paths))

    def contract_read(paths: list[str]) -> dict:
        return (session.get_contract_snapshot(fields=paths) if session is not None
                else service.get_contract_snapshot(fields=paths))

    def read(fields: list[str]) -> dict:
        paths = validate_read_fields(fields)
        contracts = [p for p in paths if p in CONTRACT_FIELDS]
        regular = [p for p in paths if p not in CONTRACT_FIELDS]
        if not contracts:
            return _confirmed_fields(regular_read(paths), paths, omitted_is_missing=True)

        # A single snapshot for all requested contract paths, including partial reads.
        snapshot = contract_read(contracts)
        if not isinstance(snapshot, dict):
            raise SupervisorContractError("Invalid authenticated contract snapshot response")
        if snapshot.get("status") != "ok":
            # Pinned ProfileDBService returns this exact legacy envelope only
            # when there is no financial profile row. Support the newer explicit
            # code too, but do not treat other unavailable responses as missing.
            legacy_missing = snapshot == {"status": "unavailable", "profile": {}, "baseline_ref": None}
            explicit_missing = (snapshot.get("status") == "unavailable" and
                                snapshot.get("error_code") == "profile_not_registered" and
                                snapshot.get("profile") == {} and snapshot.get("baseline_ref") is None)
            if legacy_missing or explicit_missing:
                contract_profile = _confirmed_fields({}, contracts, omitted_is_missing=True)
                baseline = None
            else:
                status = snapshot.get("status")
                return {"status": status if status in {"failed", "access_denied", "unavailable"} else "failed",
                        "profile": {}, "missing_info": []}
        else:
            contract_profile = _confirmed_fields(snapshot.get("profile"), contracts, omitted_is_missing=False)
            statuses = snapshot.get("field_status")
            if not isinstance(statuses, dict):
                raise SupervisorContractError("Contract snapshot requires field_status")
            for path in contracts:
                d, k = path.split(".", 1)
                if k not in contract_profile.get(d, {}):
                    raise SupervisorContractError("Contract snapshot omitted a requested field")
                expected = "missing" if contract_profile[d][k] is None else "available"
                if statuses.get(path) != expected:
                    raise SupervisorContractError("Contract snapshot status conflicts with its value")
            baseline = snapshot.get("baseline_ref")
            if not isinstance(baseline, str) or not baseline.strip():
                raise SupervisorContractError("Contract snapshot missing authenticated baseline_ref")
        regular_profile = (_confirmed_fields(regular_read(regular), regular, omitted_is_missing=True)
                           if regular else {})
        profile = _merge(contract_profile, regular_profile)
        statuses = {p: ("missing" if profile[p.split(".", 1)[0]][p.split(".", 1)[1]] is None else "available")
                    for p in paths}
        result = {"status": "ok", "profile": profile, "field_status": statuses,
                  "missing_info": [p for p in paths if statuses[p] == "missing"]}
        if baseline is not None:
            result["baseline_ref"] = baseline
        return result
    return read


def build_profile_change_reader(service: Any, *, authenticated_user_id: UUID) -> Callable[[list[str]], dict]:
    """Prefer a Profile-owned versioned read; bridge the pinned legacy service.

    Temporary compatibility fallback shares the existing reflected tables and
    session factory. It selects only allowlisted fields and their row version
    with the authenticated server UUID. No DB/schema/approval writes, and no
    fallback to a different source after a real provider fails.
    """
    if not isinstance(authenticated_user_id, UUID):
        raise TypeError("authenticated_user_id must be a verified UUID")
    provided = getattr(service, "get_profile_change_snapshot", None)
    if callable(provided):
        return provided

    def read(fields: list[str]) -> dict:
        from sqlalchemy import select
        from agent.profile import profile_db_service as db_module

        requested: dict[str, list[str]] = {}
        for path in validate_read_fields(fields):
            domain, field = path.split(".", 1)
            requested.setdefault(domain, []).append(field)
        result = {}
        with db_module.SessionLocal() as db:
            for domain, names in requested.items():
                table = db_module.TABLES[domain]()
                columns = [table.c[name] for name in names]
                stmt = select(*columns, table.c.version).where(table.c.user_id == authenticated_user_id)
                row = db.execute(stmt).mappings().one_or_none()
                if row is not None:
                    result[domain] = dict(row)
        return result
    return read
