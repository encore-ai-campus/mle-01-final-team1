
from uuid import uuid4
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from services.database import engine
from agent.profile.profile_approval_service import ProfileApprovalService

# Uses the real PostgreSQL schema; skipped when the DB is unreachable (see conftest.py).
pytestmark = pytest.mark.postgres


def test_real_profile_approval():
    user_id = uuid4()
    other_user_id = uuid4()

    with engine.connect() as conn:
        outer_transaction = conn.begin()

        try:
            # 테스트 사용자 생성
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '승인테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"approval-{user_id}@example.invalid",
                },
            )

            # 초기 월급 200만 원, 버전 1
            conn.execute(
                text("""
                    INSERT INTO public.financial_profiles
                        (user_id, monthly_net_income_krw)
                    VALUES (:user_id, 2000000)
                """),
                {"user_id": user_id},
            )

            # 서비스의 모든 트랜잭션을 테스트 연결에 묶는다.
            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)

                # 1. 변경 요청 생성
                request = service.create_change_request(
                    field="monthly_net_income_krw",
                    value=3000000,
                    expected_version=1,
                )

                assert request["status"] == "pending"

                # 2. 승인 전에는 실제 프로필이 그대로인지 확인
                before = conn.execute(
                    text("""
                        SELECT monthly_net_income_krw, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                assert before.monthly_net_income_krw == 2000000
                assert before.version == 1

                # 3. 다른 사용자에게는 승인 권한이 없다.
                other_service = ProfileApprovalService(other_user_id)

                with pytest.raises(ValueError):
                    other_service.approve_change_request(
                        request["change_id"]
                    )

                # 4. 본인 승인 후 DB 변경
                approved = service.approve_change_request(
                    request["change_id"]
                )

                assert approved["status"] == "approved"
                assert approved["new_version"] == 2

                after = conn.execute(
                    text("""
                        SELECT monthly_net_income_krw, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                assert after.monthly_net_income_krw == 3000000
                assert after.version == 2

                # 5. 같은 요청을 중복 승인할 수 없다.
                with pytest.raises(ValueError):
                    service.approve_change_request(
                        request["change_id"]
                    )

                # 6. 이전 버전으로 새로운 변경을 등록할 수 없다.
                with pytest.raises(ValueError):
                    service.create_change_request(
                        field="monthly_net_income_krw",
                        value=4000000,
                        expected_version=1,
                    )

        finally:
            # 테스트 성공/실패와 관계없이 모든 변경 취소
            outer_transaction.rollback()


def test_confirmed_profile_fields_update_basic_and_financial_profiles_together():
    user_id = uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '일괄승인테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"confirmed-fields-{user_id}@example.invalid",
                },
            )
            conn.execute(
                text("""
                    INSERT INTO public.basic_profiles
                        (user_id, region_sido, employment_status)
                    VALUES (:user_id, '부산광역시', 'employed')
                """),
                {"user_id": user_id},
            )
            conn.execute(
                text("""
                    INSERT INTO public.financial_profiles
                        (user_id, monthly_net_income_krw)
                    VALUES (:user_id, 2000000)
                """),
                {"user_id": user_id},
            )

            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)
                result = service.approve_confirmed_profile_fields([
                    {
                        "field": "monthly_net_income_krw",
                        "value": 2800000,
                        "approval_supported": True,
                    },
                    {
                        "field": "employment_status",
                        "value": "self_employed",
                        "approval_supported": True,
                    },
                    {
                        "field": "region_sido",
                        "value": "서울특별시",
                        "approval_supported": True,
                    },
                ])

                assert result["status"] == "approved"
                assert set(result["fields"]) == {
                    "monthly_net_income_krw",
                    "employment_status",
                    "region_sido",
                }

                basic = conn.execute(
                    text("""
                        SELECT region_sido, employment_status, version
                        FROM public.basic_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()
                financial = conn.execute(
                    text("""
                        SELECT monthly_net_income_krw, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                assert basic.region_sido == "서울특별시"
                assert basic.employment_status == "self_employed"
                assert basic.version == 2
                assert financial.monthly_net_income_krw == 2800000
                assert financial.version == 2
        finally:
            transaction.rollback()


def test_contract_approval_preserves_existing_records():
    user_id = uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '계약테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"contract-{user_id}@example.invalid",
                },
            )

            conn.execute(
                text("""
                    INSERT INTO public.financial_profiles
                        (user_id, holdings, liabilities, policy_benefits)
                    VALUES (
                        :user_id,
                        CAST(:holdings AS jsonb),
                        CAST(:liabilities AS jsonb),
                        CAST(:policy_benefits AS jsonb)
                    )
                """),
                {
                    "user_id": user_id,
                    "holdings": '[{"holding_id":"holding_01","product_type":"deposit","product_name":"기존 예금","status":"active"}]',
                    "liabilities": "[]",
                    "policy_benefits": "[]",
                },
            )

            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)

                # 새 적금 등록 요청
                request = service.create_change_request(
                    field="holdings",
                    value={
                        "product_type": "installment_savings",
                        "product_name": "신규 적금",
                        "monthly_contribution_krw": 300000,
                        "status": "active",
                    },
                    expected_version=1,
                    operation="create",
                )

                # 승인 전 기존 예금은 변경되지 않음
                before = conn.execute(
                    text("""
                        SELECT holdings
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).scalar_one()

                assert len(before) == 1

                # 승인 처리
                approved = service.approve_change_request(
                    request["change_id"]
                )

                assert approved["status"] == "approved"

                # 기존 예금 유지 + 신규 적금 추가
                after = conn.execute(
                    text("""
                        SELECT holdings, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                assert after.version == 2
                assert len(after.holdings) == 2
                assert after.holdings[0]["holding_id"] == "holding_01"
                assert after.holdings[1]["product_name"] == "신규 적금"
                assert after.holdings[1]["holding_id"].startswith("holding_")

        finally:
            transaction.rollback()


@pytest.mark.parametrize(
    "field,value,id_field",
    [
        (
            "liabilities",
            {
                "liability_type": "credit_loan",
                "balance_krw": 5000000,
                "status": "active",
            },
            "liability_id",
        ),
        (
            "policy_benefits",
            {
                "policy_name": "청년 지원정책",
                "status": "approved",
                "amount_krw": None,
            },
            "enrollment_id",
        ),
    ],
)
def test_approve_contract_records(field, value, id_field):
    user_id = uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '계약테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"contract-{user_id}@example.invalid",
                },
            )

            conn.execute(
                text("""
                    INSERT INTO public.financial_profiles
                        (user_id, holdings, liabilities, policy_benefits)
                    VALUES (
                        :user_id,
                        CAST(:holdings AS jsonb),
                        CAST(:liabilities AS jsonb),
                        CAST(:benefits AS jsonb)
                    )
                """),
                {
                    "user_id": user_id,
                    "holdings": "[]",
                    "liabilities": "[]",
                    "benefits": "[]",
                },
            )

            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)

                request = service.create_change_request(
                    field=field,
                    value=value,
                    expected_version=1,
                    operation="create",
                )

                approved = service.approve_change_request(
                    request["change_id"]
                )

                assert approved["status"] == "approved"

                row = conn.execute(
                    text(f"""
                        SELECT {field}, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                assert row.version == 2
                records = getattr(row, field)
                assert len(records) == 1
                assert records[0][id_field]

        finally:
            transaction.rollback()


@pytest.mark.parametrize(
    "field,id_field,original,updated",
    [
        (
            "holdings",
            "holding_id",
            {
                "holding_id": "holding_01",
                "product_type": "deposit",
                "product_name": "기존 예금",
                "balance_krw": 3000000,
                "status": "active",
            },
            {"balance_krw": 3500000},
        ),
        (
            "liabilities",
            "liability_id",
            {
                "liability_id": "loan_01",
                "liability_type": "credit_loan",
                "balance_krw": 5000000,
                "status": "active",
            },
            {"balance_krw": 4000000},
        ),
        (
            "policy_benefits",
            "enrollment_id",
            {
                "enrollment_id": "policy_01",
                "policy_name": "청년 지원정책",
                "status": "approved",
            },
            {"status": "receiving"},
        ),
    ],
)
def test_approve_contract_update(field, id_field, original, updated):
    import json

    user_id = uuid4()
    other_record = {**original, id_field: f"{id_field}_other"}
    existing = [original, other_record]

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '수정테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"update-{user_id}@example.invalid",
                },
            )

            conn.execute(
                text(f"""
                    INSERT INTO public.financial_profiles
                        (user_id, {field})
                    VALUES (:user_id, CAST(:records AS jsonb))
                """),
                {
                    "user_id": user_id,
                    "records": json.dumps(existing),
                },
            )

            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)

                request = service.create_change_request(
                    field=field,
                    value={
                        id_field: original[id_field],
                        **updated,
                    },
                    expected_version=1,
                    operation="update",
                )

                result = service.approve_change_request(
                    request["change_id"]
                )

                assert result["status"] == "approved"

                row = conn.execute(
                    text(f"""
                        SELECT {field}, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                records = getattr(row, field)

                assert row.version == 2
                assert len(records) == 2
                assert records[1] == other_record

                for key, value in updated.items():
                    assert records[0][key] == value

        finally:
            transaction.rollback()

def test_reject_change_does_not_modify_financial_profile():
    user_id = uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '거절테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"reject-{user_id}@example.invalid",
                },
            )

            conn.execute(
                text("""
                    INSERT INTO public.financial_profiles
                        (user_id, monthly_net_income_krw)
                    VALUES (:user_id, 2000000)
                """),
                {"user_id": user_id},
            )

            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)

                request = service.create_change_request(
                    field="monthly_net_income_krw",
                    value=3000000,
                    expected_version=1,
                )

                rejected = service.reject_change_request(
                    request["change_id"]
                )

                assert rejected["status"] == "rejected"

                row = conn.execute(
                    text("""
                        SELECT monthly_net_income_krw, version
                        FROM public.financial_profiles
                        WHERE user_id = :user_id
                    """),
                    {"user_id": user_id},
                ).one()

                assert row.monthly_net_income_krw == 2000000
                assert row.version == 1

                # 거절한 요청을 다시 승인할 수 없다.
                with pytest.raises(ValueError):
                    service.approve_change_request(
                        request["change_id"]
                    )

        finally:
            transaction.rollback()

def test_supervisor_change_idempotency():
    user_id = uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, '중복테스트',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"duplicate-{user_id}@example.invalid",
                },
            )

            conn.execute(
                text("""
                    INSERT INTO public.financial_profiles
                        (user_id, monthly_net_income_krw)
                    VALUES (:user_id, 2000000)
                """),
                {"user_id": user_id},
            )

            TestSessionLocal = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            with patch(
                "agent.profile.profile_approval_service.SessionLocal",
                TestSessionLocal,
            ):
                service = ProfileApprovalService(user_id)

                candidate = {
                    "change_id": "change_duplicate_test_001",
                    "field": "monthly_net_income_krw",
                    "value": 3000000,
                    "status": "needs_confirmation",
                }

                first = service.register_supervisor_change(
                    candidate,
                    expected_version=1,
                )
                second = service.register_supervisor_change(
                    candidate,
                    expected_version=1,
                )

                assert first["change_id"] == second["change_id"]
                assert first["status"] == "pending"
                assert second["status"] == "pending"

                count = conn.execute(
                    text("""
                        SELECT COUNT(*)
                        FROM public.profile_change_requests
                        WHERE user_id = :user_id
                          AND source_change_id = :source_id
                    """),
                    {
                        "user_id": user_id,
                        "source_id": candidate["change_id"],
                    },
                ).scalar_one()

                assert count == 1

        finally:
            transaction.rollback()
