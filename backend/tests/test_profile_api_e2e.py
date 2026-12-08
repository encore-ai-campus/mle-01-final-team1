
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


def test_initial_profile_http_approval():
    user_id = uuid4()

    with engine.connect() as conn:
        tx = conn.begin()

        try:
            conn.execute(
                text("""
                    INSERT INTO public.users
                        (id, email, nickname, password_hash, birth_date)
                    VALUES (
                        :id, :email, 'E2E-API',
                        'test-only-hash', DATE '2000-01-01'
                    )
                """),
                {
                    "id": user_id,
                    "email": f"api-e2e-{user_id}@example.invalid",
                },
            )

            test_sessions = sessionmaker(
                bind=conn,
                join_transaction_mode="create_savepoint",
            )

            token = create_access_token(user_id)
            headers = {"Authorization": f"Bearer {token}"}

            with patch(
                "api.auth.SessionLocal",
                test_sessions,
            ), patch(
                "agent.profile.profile_approval_service.SessionLocal",
                test_sessions,
            ):
                client = TestClient(app)

                response = client.post(
                    "/api/profile/initial",
                    headers=headers,
                    json={
                        "domain": "basic",
                        "field": "region_sigungu",
                        "value": "Seongdong",
                    },
                )

                assert response.status_code == 201, response.text
                change_id = response.json()["change_id"]

                before = conn.execute(
                    text("""
                        SELECT user_id
                        FROM public.basic_profiles
                        WHERE user_id = :id
                    """),
                    {"id": user_id},
                ).scalar_one_or_none()

                assert before is None

                approved = client.post(
                    f"/api/profile/changes/{change_id}/approve",
                    headers=headers,
                )

                assert approved.status_code == 200, approved.text

                saved = conn.execute(
                    text("""
                        SELECT region_sigungu, version
                        FROM public.basic_profiles
                        WHERE user_id = :id
                    """),
                    {"id": user_id},
                ).one()

                assert saved.region_sigungu == "Seongdong"
                assert saved.version == 1

        finally:
            tx.rollback()
