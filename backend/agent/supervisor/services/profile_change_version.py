"""Server-owned optimistic-lock baseline for explicit Profile change proposals.

Read values and versions BEFORE preparing changes. Never hydrate MainState from
this read, accept a version from the model/agent, or perform approval writes.
"""
from copy import deepcopy
from typing import Any

from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.services.profile_fields import FIELDS, validate_profile, validate_read_fields
from agent.supervisor.services.profile_prepare_adapter import normalize_prepare_result

# Current Profile Agent creates income and goal changes; living/debt are used
# by its existing missing-information check. Additional required_fields are
# projected by the caller. Keep this list aligned when adding proposal types.
PREPARE_FIELDS = (
    "basic_profile.goals",
    "financial_profile.monthly_net_income_krw",
    "financial_profile.annual_gross_income_krw",
    "financial_profile.monthly_living_expenses_krw",
    "financial_profile.monthly_debt_payment_krw",
)


class ChangeVersionError(SupervisorContractError):
    """Only fixed machine codes; never include DB values in the error."""


def positive_version(value: Any) -> bool:
    return type(value) is int and value >= 1


def validate_change_snapshot(raw: Any, fields: list[str]) -> dict:
    """An absent row has no version; a present row has all projected keys."""
    requested = {}
    for path in validate_read_fields(fields):
        domain, field = path.split(".", 1)
        requested.setdefault(domain, set()).add(field)
    if not isinstance(raw, dict) or set(raw) - set(requested):
        raise ChangeVersionError("profile_change_snapshot_invalid")
    for domain, row in raw.items():
        if (not isinstance(row, dict) or set(row) != requested[domain] | {"version"}
                or not positive_version(row.get("version"))):
            raise ChangeVersionError("profile_change_snapshot_invalid")
        try:
            validate_profile(domain, row)
        except (ValueError, TypeError, KeyError):
            raise ChangeVersionError("profile_change_snapshot_invalid") from None
    return deepcopy(raw)


def check_known_source(source: dict, domain: str, field: str, base: dict) -> None:
    """A known stale value/version must not be silently relabelled as current."""
    current = source.get(domain) or {}
    if "version" in current and current["version"] is not None:
        if not positive_version(current["version"]) or current["version"] != base["version"]:
            raise ChangeVersionError("profile_change_version_conflict")
    if field in current and (type(current[field]) is not type(base[field]) or current[field] != base[field]):
        raise ChangeVersionError("profile_change_snapshot_conflict")


def seal_changes(result: dict, snapshot: dict, source: dict) -> tuple[dict, dict]:
    """After normalizing the untrusted return, attach server-only provenance."""
    result = deepcopy(result)
    baseline: dict[str, dict] = {}
    for change in result.get("changes", []):
        domain = change["domain"] + "_profile"
        field = change["field"]
        row = snapshot.get(domain, {})
        if not positive_version(row.get("version")) or field not in row:
            raise ChangeVersionError("profile_change_version_unavailable")
        check_known_source(source, domain, field, row)
        change["expected_version"] = row["version"]
        base = baseline.setdefault(domain, {"version": row["version"]})
        base[field] = deepcopy(row[field])
    return result, baseline


def prepare_profile(ports, state: dict, args: dict, current: dict) -> tuple[dict, dict]:
    """Normal prepare is unchanged; only explicit permanent changes read DB baseline."""
    if ports.profile_agent is None:
        return {"status": "failed", "error_code": "profile_service_not_connected"}, {}
    explicit = args.get("change_requested") is True and args["is_temporary"] is False
    # Never create a new baseline for a repeated identical explicit command in this turn.
    if explicit:
        for obs in reversed(state.get("observations", [])):
            if obs.get("name") == "profile_agent" and obs.get("request") == args:
                return deepcopy(obs["result"]), deepcopy(obs.get("change_baseline", {}))
    snapshot = {d: deepcopy(current[d]) for d in FIELDS if d in current}
    if explicit:
        reader = ports.get_profile_change_snapshot
        if reader is None:
            return {"status": "failed", "error_code": "profile_change_snapshot_unavailable"}, {}
        paths = list(dict.fromkeys([*PREPARE_FIELDS, *args.get("required_fields", [])]))
        try:
            snapshot = validate_change_snapshot(reader(paths), paths)
        except ChangeVersionError as exc:
            return {"status": "failed", "error_code": str(exc)}, {}
        except Exception:
            return {"status": "failed", "error_code": "profile_change_snapshot_failed"}, {}
    payload = deepcopy(args)
    payload["current_profile"] = deepcopy(snapshot)
    payload["change_requested"] = args.get("change_requested", False)
    try:
        raw = ports.profile_agent(payload)
    except Exception:
        return {"status": "failed", "error_code": "profile_service_error"}, {}
    if isinstance(raw, dict) and raw.get("status") in ("failed", "access_denied", "unavailable"):
        return {"status": "failed", "error_code": f"profile_{raw['status']}"}, {}
    try:
        result = normalize_prepare_result(raw, current_profile=snapshot, args=args)
        if result.get("changes"):
            if not explicit:
                raise SupervisorContractError("Explicit non-temporary change required")
            # Use the version acquired before Agent invocation, never read again here.
            return seal_changes(result, snapshot, current)
        return result, {}
    except ChangeVersionError as exc:
        return {"status": "failed", "error_code": str(exc)}, {}
    except (SupervisorContractError, TypeError, KeyError, ValueError):
        return {"status": "failed", "error_code": "profile_result_invalid"}, {}


def verified_change_base(observation: dict, change: dict, source: dict) -> dict:
    """Finalize must have trusted internal provenance, not just a version-looking value."""
    domain = change["domain"] + "_profile"
    field = change["field"]
    version = change.get("expected_version")
    base = (observation.get("change_baseline") or {}).get(domain)
    if (not positive_version(version) or not isinstance(base, dict)
            or not positive_version(base.get("version")) or base["version"] != version
            or field not in base):
        raise ChangeVersionError("profile_change_version_unavailable")
    validate_profile(domain, {field: base[field]})
    check_known_source(source, domain, field, base)
    return base
