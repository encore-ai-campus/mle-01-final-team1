import pytest
from uuid import uuid4
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from api.main import app
from services.auth_service import create_access_token
from services.database import engine

# Uses the real PostgreSQL schema; skipped when the DB is unreachable (see conftest.py).
pytestmark = pytest.mark.postgres


def test_profile_and_goals_are_scoped_to_authenticated_user():
    user_id = uuid4()
    other_user_id = uuid4()

    with engine.connect() as conn:
        tx = conn.begin()

        try:
            for current_id, label in ((user_id, "one"), (other_user_id, "two")):
                conn.execute(
                    text("""
                        INSERT INTO public.users
                            (id, email, nickname, password_hash, birth_date)
                        VALUES (
                            :id, :email, :nickname, 'test-only-hash', DATE '2000-01-01'
                        )
                    """),
                    {
                        "id": current_id,
                        "email": f"profile-goals-{label}-{current_id}@example.invalid",
                        "nickname": f"사용자 {label}",
                    },
                )

            conn.execute(
                text("""
                    INSERT INTO public.basic_profiles
                        (user_id, region_sigungu, goals)
                    VALUES
                        (:user_id, 'Seongdong', CAST(:goals AS jsonb))
                """),
                {
                    "user_id": user_id,
                    "goals": '[{"goal_id":"goal_one","goal_type":"independence","target_amount_krw":20000000,"target_date":"2028-12-31","target_date_precision":"year","priority":1,"status":"active"}]',
                },
            )
            conn.execute(
                text("""
                    INSERT INTO public.basic_profiles
                        (user_id, region_sigungu, goals)
                    VALUES
                        (:user_id, 'Gangnam', CAST(:goals AS jsonb))
                """),
                {
                    "user_id": other_user_id,
                    "goals": '[{"goal_id":"goal_two","goal_type":"emergency","target_amount_krw":5000000,"target_date":"2027-12-31","target_date_precision":"year","priority":1,"status":"active"}]',
                },
            )

            test_sessions = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )
            headers = {
                "Authorization": f"Bearer {create_access_token(user_id)}"
            }

            with patch("api.auth.SessionLocal", test_sessions), patch(
                "api.profile.SessionLocal", test_sessions
            ):
                response = TestClient(app).get(
                    "/api/profile/me",
                    headers=headers,
                )

            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["basic_profile"]["region_sigungu"] == "Seongdong"
            assert payload["basic_profile"]["goals"][0]["goal_id"] == "goal_one"
            assert "goal_two" not in response.text
        finally:
            tx.rollback()


def test_goal_replacement_requires_authenticated_profile_version():
    user_id = uuid4()
    other_user_id = uuid4()

    with engine.connect() as conn:
        tx = conn.begin()

        try:
            for current_id, label in ((user_id, "one"), (other_user_id, "two")):
                conn.execute(
                    text("""
                        INSERT INTO public.users
                            (id, email, nickname, password_hash, birth_date)
                        VALUES (
                            :id, :email, :nickname, 'test-only-hash', DATE '2000-01-01'
                        )
                    """),
                    {
                        "id": current_id,
                        "email": f"goal-replace-{label}-{current_id}@example.invalid",
                        "nickname": f"사용자 {label}",
                    },
                )

            conn.execute(
                text("""
                    INSERT INTO public.basic_profiles (user_id, goals)
                    VALUES (:user_id, CAST(:goals AS jsonb))
                """),
                {
                    "user_id": user_id,
                    "goals": '[{"goal_id":"goal_one","goal_type":"independence","target_amount_krw":20000000,"target_date":"2028-12-31","target_date_precision":"year","priority":1,"status":"active"}]',
                },
            )
            conn.execute(
                text("""
                    INSERT INTO public.basic_profiles (user_id, goals)
                    VALUES (:user_id, CAST(:goals AS jsonb))
                """),
                {
                    "user_id": other_user_id,
                    "goals": "[]",
                },
            )

            test_sessions = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )
            headers = {
                "Authorization": f"Bearer {create_access_token(user_id)}"
            }
            replacement = {
                "goals": [
                    {
                        "goal_id": "goal_one",
                        "goal_type": "independence",
                        "target_amount_krw": 25000000,
                        "current_amount_krw": 3000000,
                        "target_date": "2029-12-31",
                        "target_date_precision": "year",
                        "priority": 1,
                        "status": "active",
                    }
                ],
                "expected_version": 1,
            }

            with patch(
                "api.auth.SessionLocal", test_sessions
            ), patch(
                "agent.profile.profile_approval_service.SessionLocal",
                test_sessions,
            ):
                client = TestClient(app)
                created = client.post(
                    "/api/profile/goals/changes/replace",
                    headers=headers,
                    json=replacement,
                )
                assert created.status_code == 201, created.text

                approved = client.post(
                    f"/api/profile/changes/{created.json()['change_id']}/approve",
                    headers=headers,
                )
                assert approved.status_code == 200, approved.text

            saved = conn.execute(
                text("""
                    SELECT goals, version
                    FROM public.basic_profiles
                    WHERE user_id = :user_id
                """),
                {"user_id": user_id},
            ).one()
            untouched = conn.execute(
                text("""
                    SELECT goals
                    FROM public.basic_profiles
                    WHERE user_id = :user_id
                """),
                {"user_id": other_user_id},
            ).scalar_one()

            assert saved.version == 2
            assert saved.goals[0]["target_amount_krw"] == 25000000
            assert saved.goals[0]["current_amount_krw"] == 3000000
            assert untouched == []
        finally:
            tx.rollback()
