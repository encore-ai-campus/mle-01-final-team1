from uuid import UUID

from agent.profile.profile_db_service import ProfileDBService
from agent.supervisor.tools.integration import bind_mvp_ports


def build_profile_ports(authenticated_user_id: UUID):
    """
    Build Supervisor ports for one authenticated user.

    The user ID must come from verified authentication,
    not from an LLM response or user-provided request body.
    """
    profile_service = ProfileDBService(
        authenticated_user_id=authenticated_user_id
    )

    return bind_mvp_ports(
        get_profile_fields=profile_service.get_profile_fields
    )


def build_profile_ports(authenticated_user_id: UUID):
    """인증된 사용자의 Profile 조회 기능을 Supervisor에 연결한다."""

    profile_service = ProfileDBService(
        authenticated_user_id=authenticated_user_id
    )

    contract_paths = {
        "financial_profile.holdings",
        "financial_profile.liabilities",
        "financial_profile.policy_benefits",
    }

    def get_profile_fields_with_snapshot(fields: list[str]) -> dict:
        requested = set(fields)

        # 계약 목록 전체가 필요하면 동일 시점의 스냅샷을 제공한다.
        if contract_paths.issubset(requested):
            snapshot = profile_service.get_contract_snapshot(
                fields=sorted(contract_paths)
            )

            if snapshot["status"] != "ok":
                return snapshot

            # 계약 외 필드는 기존 조회 함수로 읽는다.
            other_fields = sorted(requested - contract_paths)

            if other_fields:
                other_profile = profile_service.get_profile_fields(
                    other_fields
                )

                snapshot["profile"].update(other_profile)

            return snapshot

        # 일반 프로필 조회는 기존 동작을 유지한다.
        return profile_service.get_profile_fields(fields)

    return bind_mvp_ports(
        get_profile_fields=get_profile_fields_with_snapshot
    )


from fastapi import Depends

from api.auth import get_current_user


def get_authenticated_profile_ports(
    current_user: dict = Depends(get_current_user),
):
    """Create profile ports using a verified FastAPI user."""

    return build_profile_ports(
        authenticated_user_id=current_user["user_id"]
    )