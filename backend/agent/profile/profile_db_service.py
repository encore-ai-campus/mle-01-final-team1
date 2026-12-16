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


class ProfileDBService:
    """Read profile fields for one authenticated user."""

    def __init__(self, authenticated_user_id: UUID):
        if not isinstance(authenticated_user_id, UUID):
            raise ValueError("A verified user UUID is required.")

        # User identity cannot be changed by a tool request.
        self.user_id = authenticated_user_id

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



