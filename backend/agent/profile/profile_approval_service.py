
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from services.database import SessionLocal, reflected_table
from agent.supervisor.tools.profile_fields import REPORTED_SAVINGS_CAPACITY, validate_profile


# Existing PostgreSQL tables, reflected on first use (no DB access at import).
def change_requests():
    return reflected_table("profile_change_requests")


def financial_profiles():
    return reflected_table("financial_profiles")


def basic_profiles():
    return reflected_table("basic_profiles")


def users():
    return reflected_table("users")


class ProfileApprovalService:
    """인증된 사용자의 프로필 변경 요청을 관리한다."""

    SCALAR_FIELDS = frozenset({
        "monthly_net_income_krw",
        "annual_gross_income_krw",
        "monthly_living_expenses_krw",
        REPORTED_SAVINGS_CAPACITY,
        "total_assets_krw",
        "available_assets_krw",
        "total_debt_krw",
        "monthly_debt_payment_krw",
    })
    # Contract lists are merged item by item; scalars are replaced.
    ALLOWED_FIELDS = SCALAR_FIELDS | {"holdings", "liabilities", "policy_benefits"}

    CONFIRMED_INTAKE_FIELDS = {
        "region_sido": "basic",
        "region_sigungu": "basic",
        "employment_status": "basic",
        "household_size": "basic",
        "monthly_net_income_krw": "financial",
        "annual_gross_income_krw": "financial",
        REPORTED_SAVINGS_CAPACITY: "financial",
    }


    def get_change_request(self, change_id: str) -> dict:
        """인증된 사용자의 변경 요청만 조회한다."""
        try:
            request_id = UUID(change_id)
        except (ValueError, TypeError, AttributeError):
            raise ValueError("잘못된 change_id입니다.")

        with SessionLocal() as db:
            row = db.execute(
                select(change_requests())
                .where(change_requests().c.change_id == request_id)
                .where(change_requests().c.user_id == self.user_id)
            ).mappings().one_or_none()

        if row is None:
            raise ValueError("변경 요청을 찾을 수 없습니다.")

        return {
            "change_id": str(row["change_id"]),
            "field": row["field_name"],
            "operation": row["operation"],
            "proposed_value": row["proposed_value"],
            "expected_version": row["expected_version"],
            "status": row["status"],
        }


    def __init__(self, authenticated_user_id: UUID):
        if not isinstance(authenticated_user_id, UUID):
            raise ValueError("인증된 사용자 UUID가 필요합니다.")

        self.user_id = authenticated_user_id

    
    def create_goal_change_request(
        self,
        goal: dict,
        expected_version: int,
        operation: str = "create",
    ) -> dict:
        """기존 기본 프로필의 금융 목표 추가·수정 요청을 등록한다."""
        from copy import deepcopy
        from agent.supervisor.tools.profile_fields import RECORD_FIELDS

        if operation not in {"create", "update"}:
            raise ValueError("Invalid goal operation")

        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("Invalid expected_version")

        if not isinstance(goal, dict):
            raise ValueError("Goal must be an object")

        proposed = deepcopy(goal)

        if set(proposed) - RECORD_FIELDS["goals"]:
            raise ValueError("Unknown goal field")

        if operation == "create":
            if proposed.get("goal_id") is not None:
                raise ValueError("New goal ID must be assigned by server")
            proposed["goal_id"] = f"goal_{uuid4().hex}"
            validate_profile("basic_profile", {"goals": [proposed]})
        else:
            if not proposed.get("goal_id"):
                raise ValueError("Existing goal ID required")
            if len(proposed) == 1:
                raise ValueError("No goal fields to update")

        with SessionLocal.begin() as db:
            current = db.execute(
                select(basic_profiles().c.version)
                .where(basic_profiles().c.user_id == self.user_id)
            ).scalar_one_or_none()

            if current is None:
                raise ValueError("Basic profile not found")

            if current != expected_version:
                raise ValueError("Basic profile version conflict")

            change_id = uuid4()

            db.execute(
                insert(change_requests()).values(
                    change_id=change_id,
                    user_id=self.user_id,
                    domain="basic",
                    field_name="goals",
                    operation=operation,
                    proposed_value=proposed,
                    expected_version=expected_version,
                    status="pending",
                )
            )

        return {
            "change_id": str(change_id),
            "domain": "basic",
            "field": "goals",
            "operation": operation,
            "status": "pending",
            "expected_version": expected_version,
        }


    def create_goal_replacement_change_request(
        self,
        goals: list[dict],
        expected_version: int,
    ) -> dict:
        """Register an atomic, authenticated replacement of all saved goals."""
        from copy import deepcopy
        from agent.supervisor.tools.profile_fields import RECORD_FIELDS

        if not isinstance(goals, list) or len(goals) > 3:
            raise ValueError("목표는 최대 3개까지 저장할 수 있습니다.")

        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("올바른 expected_version이 필요합니다.")

        with SessionLocal.begin() as db:
            current = db.execute(
                select(basic_profiles())
                .where(basic_profiles().c.user_id == self.user_id)
                .with_for_update()
            ).mappings().one_or_none()

            if current is None:
                raise ValueError("기본 프로필이 등록되지 않았습니다.")

            if current["version"] != expected_version:
                raise ValueError("기본 프로필 버전이 변경되었습니다.")

            existing_ids = {
                goal.get("goal_id")
                for goal in (current["goals"] or [])
                if isinstance(goal, dict)
            }
            normalized = []

            for goal in goals:
                if not isinstance(goal, dict):
                    raise ValueError("목표 형식이 올바르지 않습니다.")

                proposed = deepcopy(goal)
                goal_id = proposed.get("goal_id")
                if goal_id is None:
                    proposed["goal_id"] = f"goal_{uuid4().hex}"
                elif goal_id not in existing_ids:
                    raise ValueError("다른 사용자의 목표는 수정할 수 없습니다.")

                if set(proposed) - RECORD_FIELDS["goals"]:
                    raise ValueError("허용되지 않은 목표 필드입니다.")
                normalized.append(proposed)

            validate_profile("basic_profile", {"goals": normalized})

            change_id = uuid4()
            db.execute(
                insert(change_requests()).values(
                    change_id=change_id,
                    user_id=self.user_id,
                    domain="basic",
                    field_name="goals",
                    operation="update",
                    proposed_value={"goals": normalized},
                    expected_version=expected_version,
                    status="pending",
                )
            )

        return {
            "change_id": str(change_id),
            "domain": "basic",
            "field": "goals",
            "operation": "update",
            "status": "pending",
            "expected_version": expected_version,
        }


    def create_basic_profile_change_request(
        self,
        field: str,
        value,
        expected_version: int,
    ) -> dict:
        """기존 일반 프로필의 변경 후보를 승인 대기로 등록한다."""
        from agent.supervisor.tools.profile_fields import FIELDS, METADATA

        allowed_fields = FIELDS["basic_profile"] - METADATA - {"goals"}

        if field not in allowed_fields:
            raise ValueError("지원하지 않는 일반 프로필 필드입니다.")

        if value is None and field not in {
            "region_sido",
            "region_sigungu",
            "employment_status",
            "household_size",
        }:
            raise ValueError("저장할 값이 필요합니다.")

        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("올바른 기준 버전이 필요합니다.")

        validate_profile("basic_profile", {field: value})

        with SessionLocal.begin() as db:
            current_version = db.execute(
                select(basic_profiles().c.version)
                .where(basic_profiles().c.user_id == self.user_id)
            ).scalar_one_or_none()

            if current_version is None:
                raise ValueError("일반 프로필이 없습니다.")

            if current_version != expected_version:
                raise ValueError("프로필 버전이 변경되었습니다.")

            change_id = uuid4()

            db.execute(
                insert(change_requests()).values(
                    change_id=change_id,
                    user_id=self.user_id,
                    domain="basic",
                    field_name=field,
                    operation="update",
                    proposed_value=value,
                    expected_version=expected_version,
                    status="pending",
                )
            )

        return {
            "change_id": str(change_id),
            "domain": "basic",
            "field": field,
            "status": "pending",
            "expected_version": expected_version,
        }
    
    def create_initial_profile_request(
        self,
        domain: str,
        field: str,
        value,
    ) -> dict:
        """프로필이 없는 사용자의 최초 저장 후보를 등록한다."""
        from sqlalchemy import insert
        from agent.supervisor.tools.profile_fields import FIELDS, METADATA

        tables = {
            "basic": ("basic_profile", basic_profiles()),
            "financial": ("financial_profile", financial_profiles()),
        }

        if domain not in tables:
            raise ValueError("지원하지 않는 프로필 도메인입니다.")

        schema_domain, table = tables[domain]

        if field not in FIELDS[schema_domain] - METADATA:
            raise ValueError("허용되지 않은 프로필 필드입니다.")

        if value is None:
            raise ValueError("최초 저장할 값이 필요합니다.")

        validate_profile(schema_domain, {field: value})

        change_id = uuid4()

        with SessionLocal.begin() as db:
            existing = db.execute(
                select(table.c.user_id)
                .where(table.c.user_id == self.user_id)
            ).scalar_one_or_none()

            if existing is not None:
                raise ValueError(
                    "이미 프로필이 있습니다. 일반 변경 요청을 사용해야 합니다."
                )

            db.execute(
                insert(change_requests()).values(
                    change_id=change_id,
                    user_id=self.user_id,
                    domain=domain,
                    field_name=field,
                    operation="create",
                    proposed_value=value,
                    expected_version=1,
                    source_change_id=f"initial:{change_id}",
                    status="pending",
                )
            )

        return {
            "change_id": str(change_id),
            "domain": domain,
            "field": field,
            "status": "pending",
            "expected_version": 1,
        }


    def save_validated_profile_fields(
        self,
        decisions: list[dict],
        snapshot: dict,
        *,
        as_of=None,
        codebook: dict | None = None,
    ) -> dict:
        """Atomically persist validated profile changes."""

        from datetime import date
        from agent.profile.information_resolution import (
            PROFILE_CANDIDATE_FIELDS,
        )
        from agent.profile.information_values import (
            validate_information_value,
        )
        from agent.profile.information_conflict import same_value

        if not isinstance(decisions, list):
            raise ValueError("Invalid profile decisions")

        if not isinstance(snapshot, dict):
            raise ValueError("Invalid profile snapshot")

        if snapshot.get("user_id") != str(self.user_id):
            raise ValueError("Profile snapshot owner mismatch")

        profiles = snapshot["profiles"]
        versions = snapshot["versions"]

        normalized = {}

        for decision in decisions:
            action = decision["action"]

            if action in {"blocked", "not_applicable"}:
                continue

            if action not in {"create", "update", "unchanged"}:
                raise ValueError("Invalid profile change action")

            path = decision["field"]

            if path not in PROFILE_CANDIDATE_FIELDS:
                raise ValueError("Unsupported automatic profile field")

            domain, field = path.split(".", 1)
            value = decision["value"]

            validate_information_value(path, value)

            if domain not in profiles or domain not in versions:
                raise ValueError("Missing profile snapshot")

            if field not in profiles[domain]:
                raise ValueError("Missing field snapshot")

            previous = profiles[domain][field]

            if field == "birth_date":
                if isinstance(previous, date):
                    previous = previous.isoformat()

            if not same_value(
                previous,
                decision["previous_value"],
            ):
                raise ValueError("Profile baseline mismatch")

            expected_action = (
                "create" if previous is None
                else "unchanged" if same_value(previous, value)
                else "update"
            )

            if action != expected_action:
                raise ValueError("Invalid profile change decision")

            if path in normalized:
                if not same_value(normalized[path]["value"], value):
                    raise ValueError("Conflicting profile values")
                continue

            normalized[path] = {
                "field": field,
                "domain": domain,
                "value": value,
                "previous_value": previous,
                "action": action,
            }

        if not normalized:
            return {
                "status": "unchanged",
                "fields": [],
                "new_versions": {},
            }

        tables = {
            "basic_profile": basic_profiles(),
            "financial_profile": financial_profiles(),
        }

        from agent.profile.profile_read_planner import (
            DEPENDENCY_GROUPS,
        )
        from agent.profile.cross_field_validation import (
            validate_cross_fields,
        )

        if as_of is None:
            from datetime import datetime
            from zoneinfo import ZoneInfo

            as_of = datetime.now(
                ZoneInfo("Asia/Seoul")
            ).date()

        if type(as_of) is not date:
            raise ValueError("Invalid reference date")

        required_fields = set(normalized)

        for group in DEPENDENCY_GROUPS:
            if required_fields.intersection(group):
                required_fields.update(group)

        for path in required_fields:
            domain, field = path.split(".", 1)

            if field not in profiles.get(domain, {}):
                raise ValueError(
                    "Missing related profile snapshot"
                )

        results = []
        new_versions = {}
        source_refs = {}

        with SessionLocal.begin() as db:
            # Serialize automatic profile writes for the same user.
            user_table = users()

            locked_user = db.execute(
                select(user_table.c.id)
                .where(user_table.c.id == self.user_id)
                .with_for_update()
            ).scalar_one_or_none()

            if locked_user is None:
                raise ValueError("Authenticated user not found")

            for domain, table in tables.items():
                items = [
                    item for item in normalized.values()
                    if item["domain"] == domain
                ]

                if not items:
                    continue

                expected_version = versions[domain]

                if expected_version is not None and (
                    type(expected_version) is not int
                    or expected_version < 1
                ):
                    raise ValueError("Invalid snapshot version")

                current = db.execute(
                    select(table)
                    .where(table.c.user_id == self.user_id)
                    .with_for_update()
                ).mappings().one_or_none()

                current_version = (
                    current["version"]
                    if current is not None
                    else None
                )

                if current_version != expected_version:
                    raise ValueError("Profile version conflict")

                # Verify every observed field, including related fields.
                for field, expected in profiles[domain].items():
                    actual = (
                        current[field]
                        if current is not None
                        else None
                    )

                    if isinstance(actual, date):
                        actual = actual.isoformat()

                    if isinstance(expected, date):
                        expected = expected.isoformat()

                    if not same_value(actual, expected):
                        raise ValueError("Profile snapshot conflict")

                # Validate the projected profile while rows are locked.
                projected_values = {}

                for path in required_fields:
                    field_domain, field = path.split(".", 1)

                    if field_domain != domain:
                        continue

                    value = (
                        current[field]
                        if current is not None
                        else None
                    )

                    if isinstance(value, date):
                        value = value.isoformat()

                    projected_values[path] = value

                for item in items:
                    path = f"{domain}.{item['field']}"
                    projected_values[path] = item["value"]

                issues = validate_cross_fields(
                    projected_values,
                    as_of=as_of,
                    codebook=codebook,
                )

                changed_fields = {
                    f"{domain}.{item['field']}"
                    for item in items
                    if item["action"] != "unchanged"
                }

                for issue in issues:
                    if changed_fields.intersection(issue["fields"]):
                        raise ValueError(
                            "Profile consistency conflict: "
                            + issue["reason"]
                        )

                changes = {}

                for item in items:
                    if item["action"] == "unchanged":
                        continue

                    field = item["field"]
                    value = item["value"]

                    if field == "birth_date" and isinstance(value, str):
                        value = date.fromisoformat(value)

                    changes[field] = value

                version = current_version

                if changes:
                    if current is None:
                        version = 1

                        db.execute(
                            insert(table).values(
                                user_id=self.user_id,
                                version=version,
                                snapshot_at=func.now(),
                                **changes,
                            )
                        )

                        operation = "create"
                    else:
                        version = current_version + 1

                        result = db.execute(
                            update(table)
                            .where(table.c.user_id == self.user_id)
                            .where(table.c.version == current_version)
                            .values(
                                **changes,
                                version=version,
                                snapshot_at=func.now(),
                            )
                        )

                        if result.rowcount != 1:
                            raise ValueError("Profile version conflict")

                        operation = "update"

                    for item in items:
                        if item["action"] == "unchanged":
                            continue

                        source_ref = f"auto_profile_{uuid4().hex}"
                        source_refs[f"{domain}.{item['field']}"] = source_ref

                        db.execute(
                            insert(change_requests()).values(
                                change_id=uuid4(),
                                user_id=self.user_id,
                                domain=domain.removesuffix("_profile"),
                                field_name=item["field"],
                                operation=operation,
                                proposed_value=item["value"],
                                expected_version=(
                                    current_version
                                    if current_version is not None
                                    else 1
                                ),
                                status="approved",
                                resolved_at=func.now(),
                                source_change_id=source_ref,
                            )
                        )

                new_versions[domain] = version

                for item in items:
                    status = {
                        "create": "saved",
                        "update": "updated",
                        "unchanged": "unchanged",
                    }[item["action"]]

                    result = {
                        "field": f"{domain}.{item['field']}",
                        "status": status,
                        "value": item["value"],
                    }

                    if status == "updated":
                        result["previous_value"] = item["previous_value"]

                    results.append(result)

        return {
            "status": (
                "saved"
                if any(
                    item["status"] in {"saved", "updated"}
                    for item in results
                )
                else "unchanged"
            ),
            "fields": results,
            "new_versions": new_versions,
            "source_refs": source_refs,
        }


    def approve_confirmed_profile_fields(
        self,
        candidates: list[dict],
    ) -> dict:
        """Atomically save explicitly confirmed scalar intake fields.

        This is the server-side counterpart of the intake confirmation action.
        It keeps the authenticated owner and optimistic version checks inside
        the existing approval service, while updating each profile domain at
        most once for a single consent action.
        """
        if not isinstance(candidates, list):
            raise ValueError("프로필 저장 후보는 목록이어야 합니다.")

        normalized: dict[str, dict] = {}
        for candidate in candidates:
            if not isinstance(candidate, dict):
                raise ValueError("프로필 저장 후보 형식이 올바르지 않습니다.")
            if candidate.get("approval_supported") is not True:
                raise ValueError("지원되지 않는 프로필 필드는 저장할 수 없습니다.")

            field = candidate.get("field")
            value = candidate.get("value")
            domain = self.CONFIRMED_INTAKE_FIELDS.get(field)
            if domain is None or value is None:
                raise ValueError("지원되지 않는 상담 프로필 필드입니다.")

            schema_domain = f"{domain}_profile"
            validate_profile(schema_domain, {field: value})
            previous = normalized.get(field)
            if previous is not None and previous["value"] != value:
                raise ValueError("같은 상담 입력 필드에 충돌하는 값이 있습니다.")
            normalized[field] = {
                "field": field,
                "value": value,
                "domain": domain,
                **({"expected_value": candidate["expected_value"]} if "expected_value" in candidate else {}),
            }

        if not normalized:
            return {"status": "approved", "fields": [], "new_versions": {}}

        tables = {
            "basic": ("basic_profile", basic_profiles()),
            "financial": ("financial_profile", financial_profiles()),
        }
        by_domain = {
            domain: [item for item in normalized.values() if item["domain"] == domain]
            for domain in tables
        }
        saved_fields: list[str] = []
        new_versions: dict[str, int] = {}

        with SessionLocal.begin() as db:
            for domain, items in by_domain.items():
                if not items:
                    continue

                schema_domain, table = tables[domain]
                current = db.execute(
                    select(table)
                    .where(table.c.user_id == self.user_id)
                    .with_for_update()
                ).mappings().one_or_none()

                values = {item["field"]: item["value"] for item in items}
                for item in items:
                    field = item["field"]
                    current_value = current[field] if current is not None else None
                    if "expected_value" in item and current_value not in (item["expected_value"], values[field]):
                        raise ValueError("상담 이후 프로필 값이 변경되었습니다.")
                if current is None:
                    version = 1
                    db.execute(
                        insert(table).values(
                            user_id=self.user_id,
                            version=version,
                            snapshot_at=func.now(),
                            **values,
                        )
                    )
                    changed = values
                    operation = "create"
                else:
                    version = current["version"]
                    changed = {
                        field: value
                        for field, value in values.items()
                        if current[field] != value
                    }
                    operation = "update"
                    if changed:
                        new_version = version + 1
                        result = db.execute(
                            update(table)
                            .where(table.c.user_id == self.user_id)
                            .where(table.c.version == version)
                            .values({
                                **changed,
                                "version": new_version,
                                "snapshot_at": func.now(),
                            })
                        )
                        if result.rowcount != 1:
                            raise ValueError("프로필 버전 검증에 실패했습니다.")
                        version = new_version

                new_versions[domain] = version
                saved_fields.extend(values)

                # Retain the existing change-request audit shape.  The
                # confirmation itself is the explicit user approval, so these
                # rows are inserted as resolved only after the profile write.
                for field, value in changed.items():
                    db.execute(
                        insert(change_requests()).values(
                            change_id=uuid4(),
                            user_id=self.user_id,
                            domain=domain,
                            field_name=field,
                            operation=operation,
                            proposed_value=value,
                            expected_version=version - (1 if operation == "update" else 0),
                            status="approved",
                            resolved_at=func.now(),
                            source_change_id=f"intake_{uuid4().hex}",
                        )
                    )

        return {
            "status": "approved",
            "fields": saved_fields,
            "new_versions": new_versions,
        }



    def create_change_request(
        self,
        field: str,
        value,
        expected_version: int,
        operation: str = "update",
    ) -> dict:
        """인증 사용자의 변경 후보를 승인 대기 상태로 등록한다."""
        from copy import deepcopy

        scalar_fields = self.SCALAR_FIELDS

        record_fields = {
            "holdings": ("holding_id", "holding"),
            "liabilities": ("liability_id", "liability"),
            "policy_benefits": ("enrollment_id", "enrollment"),
        }

        if field not in scalar_fields | set(record_fields):
            raise ValueError("허용되지 않은 프로필 필드입니다.")

        if operation not in {"create", "update"}:
            raise ValueError("지원하지 않는 작업입니다.")

        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("올바른 expected_version이 필요합니다.")

        if field in scalar_fields:
            if operation != "update":
                raise ValueError("금액 필드는 update만 지원합니다.")

            if (type(value) is not int or value < 0) and not (field == REPORTED_SAVINGS_CAPACITY and value is None):
                raise ValueError("올바른 금액이 필요합니다.")

            validate_profile("financial_profile", {field: value})
            proposed_value = value

        else:
            if not isinstance(value, dict):
                raise ValueError("계약 정보는 단일 객체여야 합니다.")

            proposed_value = deepcopy(value)
            id_field, id_prefix = record_fields[field]

            if operation == "create":
                if id_field in proposed_value:
                    raise ValueError(
                        "신규 계약 ID는 서버에서 발급해야 합니다."
                    )

                proposed_value[id_field] = (
                    f"{id_prefix}_{uuid4().hex}"
                )

                validate_profile(
                    "financial_profile",
                    {field: [proposed_value]},
                )

            else:
                record_id = proposed_value.get(id_field)

                if not isinstance(record_id, str) or not record_id.strip():
                    raise ValueError(
                        f"수정 시 기존 {id_field}가 필요합니다."
                    )

                # 수정 요청은 일부 필드만 포함할 수 있다.
                # 기존 기록과 병합한 후 전체 검증해야 한다.
                if len(proposed_value) == 1:
                    raise ValueError("수정할 필드가 없습니다.")

        change_id = uuid4()

        with SessionLocal.begin() as db:
            current_version = db.execute(
                select(financial_profiles().c.version)
                .where(financial_profiles().c.user_id == self.user_id)
            ).scalar_one_or_none()

            if current_version is None:
                raise ValueError("금융 프로필이 등록되지 않았습니다.")

            if current_version != expected_version:
                raise ValueError("프로필 버전이 변경되었습니다.")

            db.execute(
                insert(change_requests()).values(
                    change_id=change_id,
                    user_id=self.user_id,
                    domain="financial",
                    field_name=field,
                    operation=operation,
                    proposed_value=proposed_value,
                    expected_version=expected_version,
                    status="pending",
                )
            )

        return {
            "change_id": str(change_id),
            "status": "pending",
            "field": field,
            "operation": operation,
            "expected_version": expected_version,
        }


    def approve_change_request(self, change_id: str) -> dict:
        """인증된 사용자의 승인된 변경 요청을 원자적으로 저장한다."""
        from sqlalchemy import update, func
        from agent.profile.profile_change_policy import (
            merge_holding_records,
            merge_liability_records,
            merge_policy_benefit_records,
        )

        try:
            request_id = UUID(change_id)
        except (ValueError, TypeError, AttributeError):
            raise ValueError("잘못된 change_id입니다.")

        scalar_fields = self.SCALAR_FIELDS

        merge_functions = {
            "holdings": merge_holding_records,
            "liabilities": merge_liability_records,
            "policy_benefits": merge_policy_benefit_records,
        }

        with SessionLocal.begin() as db:
            # 1. 본인의 승인 대기 요청만 조회하고 잠근다.
            request = db.execute(
                select(change_requests())
                .where(change_requests().c.change_id == request_id)
                .where(change_requests().c.user_id == self.user_id)
                .with_for_update()
            ).mappings().one_or_none()

            if request is None:
                raise ValueError("변경 요청을 찾을 수 없습니다.")

            if request["status"] != "pending":
                raise ValueError("이미 처리된 변경 요청입니다.")

            
            # Initial profile creation: insert only after user approval.
            source_id = request["source_change_id"]

            if (
                isinstance(source_id, str)
                and source_id == f"initial:{request_id}"
            ):
                from agent.supervisor.tools.profile_fields import (
                    FIELDS,
                    METADATA,
                )

                if request["operation"] != "create":
                    raise ValueError("Invalid initial profile operation")

                if request["expected_version"] != 1:
                    raise ValueError("Invalid initial profile version")

                domains = {
                    "basic": ("basic_profile", basic_profiles()),
                    "financial": ("financial_profile", financial_profiles()),
                }

                if request["domain"] not in domains:
                    raise ValueError("Invalid profile domain")

                schema_domain, table = domains[request["domain"]]
                field = request["field_name"]
                value = request["proposed_value"]

                if field not in FIELDS[schema_domain] - METADATA:
                    raise ValueError("Invalid profile field")

                if value is None:
                    raise ValueError("Initial profile value is required")

                validate_profile(schema_domain, {field: value})

                existing = db.execute(
                    select(table.c.user_id)
                    .where(table.c.user_id == self.user_id)
                    .with_for_update()
                ).scalar_one_or_none()

                if existing is not None:
                    raise ValueError("Profile already exists")

                # Insert the first profile row.
                db.execute(
                    insert(table).values(
                        user_id=self.user_id,
                        version=1,
                        snapshot_at=func.now(),
                        **{field: value},
                    )
                )

                result = db.execute(
                    update(change_requests())
                    .where(change_requests().c.change_id == request_id)
                    .where(change_requests().c.user_id == self.user_id)
                    .where(change_requests().c.status == "pending")
                    .values(
                        status="approved",
                        resolved_at=func.now(),
                    )
                )

                if result.rowcount != 1:
                    raise ValueError("Initial approval failed")

                return {
                    "change_id": str(request_id),
                    "status": "approved",
                    "domain": request["domain"],
                    "field": field,
                    "new_version": 1,
                }

            
            # Goal creation or update after user approval.
            if (
                request["domain"] == "basic"
                and request["field_name"] == "goals"
                and request["operation"] in {"create", "update"}
            ):
                from copy import deepcopy

                proposed = request["proposed_value"]
                operation = request["operation"]

                if (
                    operation == "update"
                    and isinstance(proposed, dict)
                    and set(proposed) == {"goals"}
                    and isinstance(proposed["goals"], list)
                ):
                    current = db.execute(
                        select(basic_profiles())
                        .where(basic_profiles().c.user_id == self.user_id)
                        .with_for_update()
                    ).mappings().one_or_none()

                    if current is None:
                        raise ValueError("Basic profile does not exist")
                    if current["version"] != request["expected_version"]:
                        raise ValueError("Basic profile version conflict")

                    updated_goals = deepcopy(proposed["goals"])
                    validate_profile(
                        "basic_profile",
                        {"goals": updated_goals},
                    )

                    new_version = current["version"] + 1
                    result = db.execute(
                        update(basic_profiles())
                        .where(basic_profiles().c.user_id == self.user_id)
                        .where(
                            basic_profiles().c.version == current["version"]
                        )
                        .values(
                            goals=updated_goals,
                            version=new_version,
                            snapshot_at=func.now(),
                        )
                    )

                    if result.rowcount != 1:
                        raise ValueError("Goal replacement failed")

                    result = db.execute(
                        update(change_requests())
                        .where(change_requests().c.change_id == request_id)
                        .where(change_requests().c.user_id == self.user_id)
                        .where(change_requests().c.status == "pending")
                        .values(
                            status="approved",
                            resolved_at=func.now(),
                        )
                    )

                    if result.rowcount != 1:
                        raise ValueError("Goal replacement approval failed")

                    return {
                        "change_id": str(request_id),
                        "status": "approved",
                        "domain": "basic",
                        "field": "goals",
                        "new_version": new_version,
                    }

                if not isinstance(proposed, dict):
                    raise ValueError("Invalid goal data")

                current = db.execute(
                    select(basic_profiles())
                    .where(basic_profiles().c.user_id == self.user_id)
                    .with_for_update()
                ).mappings().one_or_none()

                if current is None:
                    raise ValueError("Basic profile does not exist")

                if current["version"] != request["expected_version"]:
                    raise ValueError("Basic profile version conflict")

                existing = current["goals"]

                if existing is None:
                    if operation == "update":
                        raise ValueError("Existing goals are unavailable")
                    existing = []

                if not isinstance(existing, list):
                    raise ValueError("Invalid existing goals")

                updated_goals = deepcopy(existing)
                goal_id = proposed.get("goal_id")

                if not isinstance(goal_id, str) or not goal_id:
                    raise ValueError("Valid goal_id required")

                matching = [
                    index
                    for index, goal in enumerate(updated_goals)
                    if goal.get("goal_id") == goal_id
                ]

                if operation == "create":
                    if matching:
                        raise ValueError("Goal already exists")

                    updated_goals.append(deepcopy(proposed))

                else:
                    if len(matching) != 1:
                        raise ValueError("Existing goal not found")

                    index = matching[0]

                    updated_goals[index] = {
                        **updated_goals[index],
                        **deepcopy(proposed),
                    }

                validate_profile(
                    "basic_profile",
                    {"goals": updated_goals},
                )

                new_version = current["version"] + 1

                result = db.execute(
                    update(basic_profiles())
                    .where(basic_profiles().c.user_id == self.user_id)
                    .where(
                        basic_profiles().c.version == current["version"]
                    )
                    .values(
                        goals=updated_goals,
                        version=new_version,
                        snapshot_at=func.now(),
                    )
                )

                if result.rowcount != 1:
                    raise ValueError("Goal update failed")

                result = db.execute(
                    update(change_requests())
                    .where(change_requests().c.change_id == request_id)
                    .where(change_requests().c.user_id == self.user_id)
                    .where(change_requests().c.status == "pending")
                    .values(
                        status="approved",
                        resolved_at=func.now(),
                    )
                )

                if result.rowcount != 1:
                    raise ValueError("Goal approval failed")

                return {
                    "change_id": str(request_id),
                    "status": "approved",
                    "domain": "basic",
                    "field": "goals",
                    "operation": operation,
                    "new_version": new_version,
                }


            # Existing basic profile update after user approval.
            if request["domain"] == "basic":
                from agent.supervisor.tools.profile_fields import (
                    FIELDS,
                    METADATA,
                )

                field = request["field_name"]
                value = request["proposed_value"]

                allowed = FIELDS["basic_profile"] - METADATA - {"goals"}

                if request["operation"] != "update":
                    raise ValueError("Invalid basic profile operation")

                if field not in allowed:
                    raise ValueError("Invalid basic profile field")

                if value is None and field not in {
                    "region_sido",
                    "region_sigungu",
                    "employment_status",
                    "household_size",
                }:
                    raise ValueError("Basic profile value is required")

                validate_profile("basic_profile", {field: value})

                current = db.execute(
                    select(basic_profiles())
                    .where(basic_profiles().c.user_id == self.user_id)
                    .with_for_update()
                ).mappings().one_or_none()

                if current is None:
                    raise ValueError("Basic profile does not exist")

                if current["version"] != request["expected_version"]:
                    raise ValueError("Basic profile version conflict")

                new_version = current["version"] + 1

                result = db.execute(
                    update(basic_profiles())
                    .where(basic_profiles().c.user_id == self.user_id)
                    .where(
                        basic_profiles().c.version == current["version"]
                    )
                    .values({
                        field: value,
                        "version": new_version,
                        "snapshot_at": func.now(),
                    })
                )

                if result.rowcount != 1:
                    raise ValueError("Basic profile update failed")

                result = db.execute(
                    update(change_requests())
                    .where(change_requests().c.change_id == request_id)
                    .where(change_requests().c.user_id == self.user_id)
                    .where(change_requests().c.status == "pending")
                    .values(
                        status="approved",
                        resolved_at=func.now(),
                    )
                )

                if result.rowcount != 1:
                    raise ValueError("Basic profile approval failed")

                return {
                    "change_id": str(request_id),
                    "status": "approved",
                    "domain": "basic",
                    "field": field,
                    "new_version": new_version,
                }


            if request["domain"] != "financial":
                raise ValueError("지원하지 않는 프로필 도메인입니다.")

            field = request["field_name"]
            value = request["proposed_value"]
            operation = request["operation"]

            if field not in scalar_fields | set(merge_functions):
                raise ValueError("허용되지 않은 필드입니다.")

            # 2. 현재 금융 프로필을 잠그고 버전을 확인한다.
            current = db.execute(
                select(financial_profiles())
                .where(financial_profiles().c.user_id == self.user_id)
                .with_for_update()
            ).mappings().one_or_none()

            if current is None:
                raise ValueError("금융 프로필이 없습니다.")

            if current["version"] != request["expected_version"]:
                raise ValueError(
                    "프로필 버전이 변경되어 다시 승인이 필요합니다."
                )

            # 3. 변경값을 결정한다.
            if field in scalar_fields:
                if operation != "update":
                    raise ValueError("금액 필드는 update만 지원합니다.")

                if (type(value) is not int or value < 0) and not (field == REPORTED_SAVINGS_CAPACITY and value is None):
                    raise ValueError("올바르지 않은 금액입니다.")

                updated_value = value

            else:
                # 여기서 NULL은 잠근 행에서 직접 읽은 "저장된 적 없음"이다.
                # 사용자가 승인한 첫 계약 추가만 허용하고, 수정은 허용하지 않는다.
                existing = current[field]

                if existing is None and operation == "create":
                    existing = []

                if not isinstance(existing, list):
                    raise ValueError(
                        "기존 계약 목록이 확인되지 않아 수정할 수 없습니다."
                    )

                if not isinstance(value, dict):
                    raise ValueError("계약 변경값이 올바르지 않습니다.")

                updated_value = merge_functions[field](
                    existing,
                    value,
                    operation=operation,
                )

            validate_profile(
                "financial_profile",
                {field: updated_value},
            )
            if (
                field == "monthly_debt_payment_krw"
                and current["total_debt_krw"] == 0
                and updated_value != 0
            ):
                raise ValueError("총부채가 0원이면 월 부채 상환액도 0원이어야 합니다.")

            # 4. 기존 버전 조건으로 금융 프로필을 수정한다.
            new_version = current["version"] + 1

            updates = {
                field: updated_value,
                "version": new_version,
                "snapshot_at": func.now(),
            }
            if field == "total_debt_krw" and updated_value == 0:
                updates["monthly_debt_payment_krw"] = 0

            result = db.execute(
                update(financial_profiles())
                .where(financial_profiles().c.user_id == self.user_id)
                .where(
                    financial_profiles().c.version == current["version"]
                )
                .values(updates)
            )

            if result.rowcount != 1:
                raise ValueError("프로필 업데이트에 실패했습니다.")

            # 5. 저장 성공 시에만 요청 상태를 승인으로 변경한다.
            db.execute(
                update(change_requests())
                .where(change_requests().c.change_id == request_id)
                .where(change_requests().c.user_id == self.user_id)
                .where(change_requests().c.status == "pending")
                .values(
                    status="approved",
                    resolved_at=func.now(),
                )
            )

        return {
            "change_id": str(request_id),
            "status": "approved",
            "field": field,
            "new_version": new_version,
        }

    
    def reject_change_request(self, change_id: str) -> dict:
        """인증된 사용자의 승인 대기 요청을 거절한다."""
        from sqlalchemy import update, func

        try:
            request_id = UUID(change_id)
        except (ValueError, TypeError, AttributeError):
            raise ValueError("잘못된 change_id입니다.")

        with SessionLocal.begin() as db:
            request = db.execute(
                select(change_requests())
                .where(change_requests().c.change_id == request_id)
                .where(change_requests().c.user_id == self.user_id)
                .with_for_update()
            ).mappings().one_or_none()

            if request is None:
                raise ValueError("변경 요청을 찾을 수 없습니다.")

            if request["status"] != "pending":
                raise ValueError("이미 처리된 변경 요청입니다.")

            result = db.execute(
                update(change_requests())
                .where(change_requests().c.change_id == request_id)
                .where(change_requests().c.user_id == self.user_id)
                .where(change_requests().c.status == "pending")
                .values(
                    status="rejected",
                    resolved_at=func.now(),
                )
            )

            if result.rowcount != 1:
                raise ValueError("거절 처리에 실패했습니다.")

        return {
            "change_id": str(request_id),
            "status": "rejected",
        }


    def register_supervisor_change(
        self,
        candidate: dict,
        expected_version: int,
    ) -> dict:
        """Supervisor 변경 후보를 중복 없이 승인 대기 요청으로 등록한다."""
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        if not isinstance(candidate, dict):
            raise ValueError("변경 후보 형식이 올바르지 않습니다.")

        if candidate.get("status") != "needs_confirmation":
            raise ValueError("승인 대기 후보만 등록할 수 있습니다.")

        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("올바른 기준 버전이 필요합니다.")

        source_id = candidate.get("change_id")
        if not isinstance(source_id, str) or not source_id.startswith("change_"):
            raise ValueError("Supervisor 변경 ID가 올바르지 않습니다.")

        field = candidate.get("field")
        value = candidate.get("value")

        if field not in {
            "monthly_net_income_krw",
            "annual_gross_income_krw",
        }:
            raise ValueError("현재 Supervisor 연결은 소득 변경만 지원합니다.")

        if type(value) is not int or value < 0:
            raise ValueError("올바른 소득 금액이 필요합니다.")

        with SessionLocal.begin() as db:
            # 현재 금융 프로필의 버전 확인
            version = db.execute(
                select(financial_profiles().c.version)
                .where(financial_profiles().c.user_id == self.user_id)
            ).scalar_one_or_none()

            if version is None:
                raise ValueError("금융 프로필이 등록되지 않았습니다.")

            # 버전을 조회한 다음 비교해야 한다.
            if version != expected_version:
                raise ValueError(
                    "변경 후보 생성 후 프로필 버전이 바뀌었습니다."
                )

            # 같은 source_change_id가 이미 등록되어 있으면 재사용
            existing = db.execute(
                select(change_requests())
                .where(change_requests().c.user_id == self.user_id)
                .where(change_requests().c.source_change_id == source_id)
            ).mappings().one_or_none()

            if existing is not None:
                if (
                    existing["field_name"] != field
                    or existing["proposed_value"] != value
                ):
                    raise ValueError("같은 변경 ID에 다른 값이 전달되었습니다.")

                return {
                    "change_id": str(existing["change_id"]),
                    "source_change_id": source_id,
                    "status": existing["status"],
                    "field": field,
                    "expected_version": existing["expected_version"],
                }

            change_id = uuid4()

            stmt = pg_insert(change_requests()).values(
                change_id=change_id,
                user_id=self.user_id,
                domain="financial",
                field_name=field,
                operation="update",
                proposed_value=value,
                expected_version=version,
                source_change_id=source_id,
                status="pending",
            ).on_conflict_do_nothing(
                index_elements=[
                    change_requests().c.user_id,
                    change_requests().c.source_change_id,
                ],
                index_where=change_requests().c.source_change_id.is_not(None),
            ).returning(change_requests().c.change_id)

            inserted_id = db.execute(stmt).scalar_one_or_none()

            if inserted_id is None:
                # 동시 요청으로 다른 트랜잭션이 먼저 등록한 경우
                existing = db.execute(
                    select(change_requests())
                    .where(change_requests().c.user_id == self.user_id)
                    .where(change_requests().c.source_change_id == source_id)
                ).mappings().one()

                if (
                    existing["field_name"] != field
                    or existing["proposed_value"] != value
                ):
                    raise ValueError("동일 ID의 변경 내용이 일치하지 않습니다.")

                return {
                    "change_id": str(existing["change_id"]),
                    "source_change_id": source_id,
                    "status": existing["status"],
                    "field": field,
                    "expected_version": existing["expected_version"],
                }

        return {
            "change_id": str(change_id),
            "source_change_id": source_id,
            "status": "pending",
            "field": field,
            "expected_version": version,
        }







