
import pytest
from uuid import uuid4
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.orm import Session

from services.database import engine
from agent.profile.profile_db_service import ProfileDBService

# Uses the real PostgreSQL schema; skipped when the DB is unreachable (see conftest.py).
pytestmark = pytest.mark.postgres


def test_real_postgres_contract_snapshot():
    user_id = uuid4()
    other_user_id = uuid4()

    # 실제 PostgreSQL 연결을 사용하되,
    # 모든 변경을 하나의 바깥 트랜잭션에 묶는다.
    with engine.connect() as conn:
        transaction = conn.begin()

        try:
            # 테스트용 회원 생성
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES
                        (:id, :email, '스냅샷테스트',
                         'test-only-hash', DATE '2000-01-01')
                """),
                {
                    "id": user_id,
                    "email": f"snapshot-{user_id}@example.invalid",
                },
            )


            # 테스트용 금융 프로필 생성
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
                    "holdings": '[{"holding_id":"holding_test_01","product_type":"deposit","product_name":"테스트 예금","balance_krw":3000000,"status":"active"}]',
                    "liabilities": "[]",
                    "policy_benefits": "[]",
                },
            )


            # 서비스 내부 세션도 같은 트랜잭션 사용
            def test_session():
                return Session(
                    bind=conn,
                    join_transaction_mode="create_savepoint",
                )

            with patch(
                "agent.profile.profile_db_service.SessionLocal",
                side_effect=test_session,
            ):
                service = ProfileDBService(user_id)

                # 1. 실제 스냅샷 생성
                snapshot = service.get_contract_snapshot()

                assert snapshot["status"] == "ok"
                baseline_ref = snapshot["baseline_ref"]
                assert baseline_ref

                # 2. 생성한 스냅샷으로 실제 계약 재조회
                result = service.get_contract_facts(
                    baseline_ref=baseline_ref,
                    entity_refs=["holding_test_01"],
                    fact_fields=[
                        "product_name",
                        "balance_krw",
                    ],
                )

                assert result["status"] == "ok"
                assert len(result["facts"]) == 1
                assert result["facts"][0]["fields"] == {
                    "product_name": "테스트 예금",
                    "balance_krw": 3000000,
                }

                # 3. 다른 사용자의 접근 차단
                other_service = ProfileDBService(other_user_id)

                denied = other_service.get_contract_facts(
                    baseline_ref=baseline_ref,
                    entity_refs=["holding_test_01"],
                    fact_fields=["balance_krw"],
                )

                assert denied["status"] == "access_denied"
                assert denied["facts"] == []

        finally:
            # 테스트 성공/실패와 관계없이 DB 변경 취소
            transaction.rollback()
