from uuid import uuid4

from fastapi.testclient import TestClient

from api import auth
from api.main import app
from api.consultation_sessions import ConsultationSessions, SessionError
from services import account_deletion


class _FakeResult:
    def __init__(self, row=None, rowcount=1):
        self.row = row
        self.rowcount = rowcount

    def mappings(self):
        return self

    def one_or_none(self):
        return self.row


class _FakeDatabase:
    def __init__(self, user, fail_on_delete=False):
        self.user = user
        self.fail_on_delete = fail_on_delete
        self.statements = []
        self.delete_count = 0

    def execute(self, statement, params=None):
        self.statements.append(statement)
        if getattr(statement, "is_delete", False):
            self.delete_count += 1
            if self.fail_on_delete and self.delete_count == 3:
                raise RuntimeError("simulated database failure")
            return _FakeResult(rowcount=1)
        if getattr(statement, "is_select", False) and hasattr(statement, "_where_criteria"):
            return _FakeResult(row=self.user)
        return _FakeResult()


class _FakeTransaction:
    def __init__(self, database):
        self.database = database
        self.exit_exception = None

    def __enter__(self):
        return self.database

    def __exit__(self, exc_type, exc, traceback):
        self.exit_exception = exc
        return False


def _tables():
    from sqlalchemy import Column, MetaData, Table, Text
    from sqlalchemy.dialects.postgresql import UUID

    metadata = MetaData()
    users = Table(
        "users", metadata,
        Column("id", UUID(as_uuid=True), primary_key=True),
        Column("password_hash", Text, nullable=False),
    )
    child_tables = [
        Table(name, metadata, Column("user_id", UUID(as_uuid=True)))
        for name in (
            "profile_change_requests",
            "profile_contract_snapshots",
            "memories",
            "basic_profiles",
            "financial_profiles",
        )
    ]
    return {table.name: table for table in [users, *child_tables]}


def test_delete_account_requires_authentication():
    with TestClient(app) as client:
        response = client.request(
            "DELETE",
            "/api/users/me",
            json={"password": "Test1234!"},
        )

    assert response.status_code == 401


def test_delete_account_uses_authenticated_user_and_returns_no_content(monkeypatch):
    user_id = uuid4()
    calls = []

    def fake_delete_account(authenticated_user_id, password):
        calls.append((authenticated_user_id, password))

    monkeypatch.setattr(auth, "delete_user_account", fake_delete_account)
    app.dependency_overrides[auth.get_current_user] = lambda: {
        "user_id": user_id,
        "email": "owner@example.com",
    }

    try:
        with TestClient(app) as client:
            response = client.request(
                "DELETE",
                "/api/users/me",
                json={"password": "Test1234!"},
            )
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)

    assert response.status_code == 204
    assert response.content == b""
    assert calls == [(user_id, "Test1234!")]


def test_delete_account_rejects_a_client_supplied_user_id():
    app.dependency_overrides[auth.get_current_user] = lambda: {
        "user_id": uuid4(),
        "email": "owner@example.com",
    }

    try:
        with TestClient(app) as client:
            response = client.request(
                "DELETE",
                "/api/users/me",
                json={
                    "password": "Test1234!",
                    "user_id": str(uuid4()),
                },
            )
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)

    assert response.status_code == 422


def test_delete_account_returns_forbidden_for_a_wrong_current_password(monkeypatch):
    monkeypatch.setattr(
        auth,
        "delete_user_account",
        lambda *_args: (_ for _ in ()).throw(auth.InvalidCurrentPasswordError()),
    )
    app.dependency_overrides[auth.get_current_user] = lambda: {
        "user_id": uuid4(),
        "email": "owner@example.com",
    }

    try:
        with TestClient(app) as client:
            response = client.request(
                "DELETE",
                "/api/users/me",
                json={"password": "Wrong1234!"},
            )
    finally:
        app.dependency_overrides.pop(auth.get_current_user, None)

    assert response.status_code == 403


def test_delete_is_allowed_by_cors_preflight():
    with TestClient(app) as client:
        response = client.options(
            "/api/users/me",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "DELETE",
                "Access-Control-Request-Headers": "Authorization,Content-Type",
            },
        )

    assert response.status_code == 200
    assert "DELETE" in response.headers["access-control-allow-methods"]


def test_delete_user_account_verifies_password_and_deletes_all_personal_tables(monkeypatch):
    from services.auth_service import hash_password

    user_id = uuid4()
    database = _FakeDatabase({"id": user_id, "password_hash": hash_password("Test1234!")})
    transaction = _FakeTransaction(database)
    tables = _tables()

    monkeypatch.setattr(account_deletion, "SessionLocal", type("Session", (), {
        "begin": staticmethod(lambda: transaction),
    }))
    monkeypatch.setattr(account_deletion, "reflected_table", tables.__getitem__)

    account_deletion.delete_user_account(user_id, "Test1234!")

    assert database.delete_count == 6
    assert [statement.table.name for statement in database.statements if getattr(statement, "is_delete", False)] == [
        "profile_change_requests",
        "profile_contract_snapshots",
        "memories",
        "basic_profiles",
        "financial_profiles",
        "users",
    ]
    assert transaction.exit_exception is None


def test_delete_user_account_rejects_wrong_password_before_deleting(monkeypatch):
    from services.auth_service import hash_password

    user_id = uuid4()
    database = _FakeDatabase({"id": user_id, "password_hash": hash_password("Test1234!")})
    transaction = _FakeTransaction(database)
    tables = _tables()

    monkeypatch.setattr(account_deletion, "SessionLocal", type("Session", (), {
        "begin": staticmethod(lambda: transaction),
    }))
    monkeypatch.setattr(account_deletion, "reflected_table", tables.__getitem__)

    try:
        account_deletion.delete_user_account(user_id, "Wrong1234!")
    except account_deletion.InvalidCurrentPasswordError:
        pass
    else:
        raise AssertionError("wrong password was accepted")

    assert database.delete_count == 0
    assert transaction.exit_exception is not None


def test_delete_user_account_rolls_back_when_a_delete_fails(monkeypatch):
    from services.auth_service import hash_password

    user_id = uuid4()
    database = _FakeDatabase(
        {"id": user_id, "password_hash": hash_password("Test1234!")},
        fail_on_delete=True,
    )
    transaction = _FakeTransaction(database)
    tables = _tables()

    monkeypatch.setattr(account_deletion, "SessionLocal", type("Session", (), {
        "begin": staticmethod(lambda: transaction),
    }))
    monkeypatch.setattr(account_deletion, "reflected_table", tables.__getitem__)

    try:
        account_deletion.delete_user_account(user_id, "Test1234!")
    except RuntimeError:
        pass
    else:
        raise AssertionError("database failure was swallowed")

    assert transaction.exit_exception is not None


def test_remove_owner_discards_all_in_process_consultations():
    sessions = ConsultationSessions()

    with sessions.checkout("deleted-user") as first:
        first_id = first.consultation_id
    with sessions.checkout("deleted-user"):
        pass
    with sessions.checkout("other-user") as other:
        other_id = other.consultation_id

    assert sessions.remove_owner("deleted-user") == 2

    try:
        with sessions.checkout("deleted-user", first_id):
            raise AssertionError("deleted owner's session remained available")
    except SessionError:
        pass

    with sessions.checkout("other-user", other_id):
        pass
