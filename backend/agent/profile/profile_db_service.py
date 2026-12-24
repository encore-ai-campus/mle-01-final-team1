from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy import select

from services.database import SessionLocal, reflected_table
from agent.supervisor.tools.profile_fields import (
    validate_read_fields,
    validate_profile,
)


# Existing PostgreSQL tables, reflected on first use (no DB access at import).
def basic_profiles():
    return reflected_table("basic_profiles")


def financial_profiles():
    return reflected_table("financial_profiles")


TABLES = {
    "basic_profile": basic_profiles,
    "financial_profile": financial_profiles,
}


class ProfileReadSession:
    """Request-scoped read-through cache for one authenticated profile service."""

    _MISSING = object()

    def __init__(self, service: "ProfileDBService"):
        self._service = service
        self._regular: dict[str, Any] = {}
        self._regular_loaded: set[str] = set()
        self._save_snapshot: dict[str, Any] | None = None
        self._save_snapshot_paths: set[str] = set()
        self._contract_snapshot: dict[str, Any] | None = None
        self._contract_snapshot_paths: set[str] = set()

    @staticmethod
    def _nested(values: dict[str, Any], paths: list[str]) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for path in paths:
            domain, field = path.split(".", 1)
            value = values.get(path, ProfileReadSession._MISSING)
            if value is not ProfileReadSession._MISSING:
                result.setdefault(domain, {})[field] = deepcopy(value)
        return result

    def get_profile_fields(self, fields: list[str]) -> dict:
        """Load only uncached fields and preserve explicit null values."""

        paths = validate_read_fields(fields)
        missing = [path for path in paths if path not in self._regular_loaded]
        if missing:
            raw = self._service.get_profile_fields(missing)
            if not isinstance(raw, dict):
                raise ValueError("Invalid profile read response")
            loaded: dict[str, Any] = {}
            for path in missing:
                domain, field = path.split(".", 1)
                if domain not in raw:
                    loaded[path] = None
                    continue
                values = raw[domain]
                if not isinstance(values, dict) or field not in values:
                    raise ValueError("Profile read omitted a requested field")
                loaded[path] = deepcopy(values[field])
            self._regular.update(loaded)
            self._regular_loaded.update(missing)
        return self._nested(self._regular, paths)

    def get_profile_save_snapshot(self, fields: list[str]) -> dict:
        """Reuse a previously captured superset snapshot in this request."""

        if isinstance(fields, list) and not fields:
            return self._service.get_profile_save_snapshot(fields)

        paths = validate_read_fields(fields)
        requested = set(paths)
        if self._save_snapshot is not None and requested <= self._save_snapshot_paths:
            snapshot = deepcopy(self._save_snapshot)
            flat = {
                f"{domain}.{field}": value
                for domain, values in snapshot["profiles"].items()
                for field, value in values.items()
            }
            profiles = self._nested(flat, paths)
            versions = {
                domain: snapshot["versions"].get(domain)
                for domain in {path.split(".", 1)[0] for path in paths}
            }
            return {"user_id": snapshot["user_id"], "profiles": profiles, "versions": versions}

        snapshot = self._service.get_profile_save_snapshot(paths)
        if not isinstance(snapshot, dict):
            raise ValueError("Invalid profile save snapshot response")
        self._save_snapshot = deepcopy(snapshot)
        self._save_snapshot_paths = requested
        loaded_paths = set()
        for domain, values in (snapshot.get("profiles") or {}).items():
            for field, value in (values or {}).items():
                path = f"{domain}.{field}"
                self._regular[path] = deepcopy(value)
                self._regular_loaded.add(path)
                loaded_paths.add(path)
        for path in paths:
            if path not in loaded_paths:
                self._regular[path] = None
                self._regular_loaded.add(path)
        return deepcopy(snapshot)

    def get_contract_snapshot(self, fields: list[str] | None = None, as_of: str | None = None) -> dict:
        """Reuse a contract snapshot only when it covers requested fields."""

        paths = validate_read_fields(fields or [
            "financial_profile.holdings",
            "financial_profile.liabilities",
            "financial_profile.policy_benefits",
        ])
        requested = set(paths)
        if self._contract_snapshot is not None and requested == self._contract_snapshot_paths:
            snapshot = deepcopy(self._contract_snapshot)
            if snapshot.get("status") != "ok":
                return snapshot
            values = (snapshot.get("profile") or {}).get("financial_profile") or {}
            snapshot["profile"] = {"financial_profile": {
                path.split(".", 1)[1]: deepcopy(values.get(path.split(".", 1)[1]))
                for path in paths
            }}
            statuses = snapshot.get("field_status") or {}
            snapshot["field_status"] = {path: statuses.get(path) for path in paths}
            return snapshot

        snapshot = self._service.get_contract_snapshot(fields=paths, as_of=as_of)
        if not isinstance(snapshot, dict):
            raise ValueError("Invalid contract snapshot response")
        if snapshot.get("status") in {"ok", "unavailable"}:
            self._contract_snapshot = deepcopy(snapshot)
            self._contract_snapshot_paths = requested
        return deepcopy(snapshot)

    def invalidate(self) -> None:
        """Drop request-local values after a successful profile write."""

        self._regular.clear()
        self._regular_loaded.clear()
        self._save_snapshot = None
        self._save_snapshot_paths.clear()
        self._contract_snapshot = None
        self._contract_snapshot_paths.clear()


class ProfileDBService:
    """Read profile fields for one authenticated user."""

    def __init__(self, authenticated_user_id: UUID):
        if not isinstance(authenticated_user_id, UUID):
            raise ValueError("A verified user UUID is required.")

        # User identity cannot be changed by a tool request.
        self.user_id = authenticated_user_id

    def begin_read_session(self) -> ProfileReadSession:
        """Create a cache scoped to the caller's current request."""

        return ProfileReadSession(self)

    def get_profile_fields(self, fields: list[str]) -> dict:
        """Return only requested fields without modifying the DB."""

        paths = validate_read_fields(fields)

        requested = {
            "basic_profile": [],
            "financial_profile": [],
        }

        for path in paths:
            domain, field = path.split(".", 1)
            requested[domain].append(field)

        result = {}

        with SessionLocal() as db:
            for domain, field_names in requested.items():
                if not field_names:
                    continue

                table = TABLES[domain]()

                stmt = (
                    select(*(table.c[name] for name in field_names))
                    .where(table.c.user_id == self.user_id)
                )

                row = db.execute(stmt).mappings().one_or_none()

                if row is None:
                    # Profile row has not been registered.
                    continue

                values = dict(row)

                # Validate DB values against Supervisor's schema.
                validate_profile(domain, values)

                result[domain] = values

        return result


    def get_profile_save_snapshot(
        self,
        fields: list[str],
    ) -> dict:
        """Read profile values and versions for safe persistence."""

        from agent.profile.information_resolution import (
            PROFILE_CANDIDATE_FIELDS,
        )

        if isinstance(fields, list) and not fields:
            return {
                "user_id": str(self.user_id),
                "profiles": {},
                "versions": {},
            }

        paths = validate_read_fields(fields)

        if not set(paths).issubset(PROFILE_CANDIDATE_FIELDS):
            raise ValueError("Unsupported profile save field")

        requested = {
            "basic_profile": [],
            "financial_profile": [],
        }

        for path in paths:
            domain, field = path.split(".", 1)
            requested[domain].append(field)

        profiles = {}
        versions = {}

        if not paths:
            return {
                "user_id": str(self.user_id),
                "profiles": profiles,
                "versions": versions,
            }

        with SessionLocal() as db:
            for domain, field_names in requested.items():
                if not field_names:
                    continue

                table = TABLES[domain]()

                stmt = (
                    select(
                        table.c.version,
                        *(table.c[name] for name in field_names),
                    )
                    .where(table.c.user_id == self.user_id)
                )

                row = db.execute(stmt).mappings().one_or_none()

                if row is None:
                    profiles[domain] = {
                        name: None
                        for name in field_names
                    }
                    versions[domain] = None
                    continue

                version = row["version"]

                if type(version) is not int or version < 1:
                    raise ValueError("Invalid profile version")

                values = {
                    name: row[name]
                    for name in field_names
                }

                validate_profile(domain, values)

                profiles[domain] = values
                versions[domain] = version

        return {
            "user_id": str(self.user_id),
            "profiles": profiles,
            "versions": versions,
        }


    def get_contract_snapshot(
        self,
        fields: list[str] | None = None,
        as_of: str | None = None,
    ) -> dict:
        """인증된 사용자의 금융 계약을 고정된 스냅샷으로 저장한다."""
        from uuid import uuid4
        from sqlalchemy import insert

        if as_of is not None:
            raise ValueError("과거 시점 스냅샷 조회는 지원하지 않습니다.")

        contract_fields = (
            "holdings",
            "liabilities",
            "policy_benefits",
        )

        paths = validate_read_fields(
            fields or [
                f"financial_profile.{field}"
                for field in contract_fields
            ]
        )

        allowed = {
            f"financial_profile.{field}"
            for field in contract_fields
        }

        if not set(paths).issubset(allowed):
            raise ValueError("계약 정보 필드만 조회할 수 있습니다.")

        snapshot_table = reflected_table("profile_contract_snapshots")

        with SessionLocal() as db:
            with db.begin():
                stmt = (
                    select(
                        financial_profiles().c.version,
                        *(
                            financial_profiles().c[field]
                            for field in contract_fields
                        ),
                    )
                    .where(financial_profiles().c.user_id == self.user_id)
                )

                row = db.execute(stmt).mappings().one_or_none()

                if row is None:
                    return {
                        "status": "unavailable",
                        "profile": {},
                        "baseline_ref": None,
                    }

                values = dict(row)
                version = values.pop("version")

                validate_profile("financial_profile", values)

                baseline_ref = uuid4()

                db.execute(
                    insert(snapshot_table).values(
                        baseline_ref=baseline_ref,
                        user_id=self.user_id,
                        profile_version=version,
                        snapshot_data=values,
                    )
                )

        requested_names = {
            path.split(".", 1)[1] for path in paths
        }

        profile = {
            "financial_profile": {
                key: values[key]
                for key in requested_names
            }
        }

        return {
            "status": "ok",
            "baseline_ref": str(baseline_ref),
            "profile": profile,
            "field_status": {
                path: (
                    "missing"
                    if values[path.split(".", 1)[1]] is None
                    else "available"
                )
                for path in paths
            },
        }

    def get_contract_facts(
        self,
        baseline_ref: str,
        entity_refs: list[str],
        fact_fields: list[str],
    ) -> dict:
        """인증된 사용자 소유의 계약 스냅샷에서 필요한 사실만 조회한다."""
        from uuid import UUID
        from sqlalchemy import select

        try:
            snapshot_id = UUID(baseline_ref)
        except (ValueError, TypeError, AttributeError):
            raise ValueError("잘못된 baseline_ref입니다.")

        allowed_collections = {
            "holdings": "holding_id",
            "liabilities": "liability_id",
            "policy_benefits": "enrollment_id",
        }

        allowed_fields = {
            "product_name", "product_type", "institution_name",
            "balance_krw", "principal_krw", "monthly_contribution_krw",
            "annual_rate_pct", "rate_type", "opened_at",
            "maturity_date", "status", "liability_type",
            "monthly_payment_krw", "repayment_method",
            "policy_name", "benefit_type", "amount_krw",
            "payment_frequency", "start_date", "end_date",
        }

        if not set(fact_fields).issubset(allowed_fields):
            raise ValueError("허용되지 않은 계약 필드입니다.")

        snapshot_table = reflected_table("profile_contract_snapshots")

        with SessionLocal() as db:
            stmt = (
                select(snapshot_table.c.snapshot_data)
                .where(snapshot_table.c.baseline_ref == snapshot_id)
                .where(snapshot_table.c.user_id == self.user_id)
            )

            row = db.execute(stmt).mappings().one_or_none()

        if row is None:
            return {"status": "access_denied", "facts": []}

        data = row["snapshot_data"]
        facts = []

        for collection, id_field in allowed_collections.items():
            for record in data.get(collection) or []:
                if record.get(id_field) not in entity_refs:
                    continue

                facts.append({
                    "entity_ref": record[id_field],
                    "baseline_ref": baseline_ref,
                    "source_kind": "contract_snapshot",
                    "fields": {
                        field: record[field]
                        for field in fact_fields
                        if field in record
                    },
                })

        return {"status": "ok", "facts": facts}



