"""상태 확인 API의 DB 연결 확인과 PostgreSQL 연결 실패 응답."""
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

import api.main as main


def _fail():
    raise ConnectionError("db://user:secret@host")


def test_health_is_ok_when_every_dependency_answers(monkeypatch):
    monkeypatch.setattr(main, "DEPENDENCY_CHECKS", {"postgres": lambda: None, "neo4j": lambda: None})
    res = TestClient(main.app).get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "service": "youth-finance-api",
                          "checks": {"postgres": "ok", "neo4j": "ok"}}


def test_health_reports_only_which_dependency_is_down(monkeypatch):
    monkeypatch.setattr(main, "DEPENDENCY_CHECKS", {"postgres": lambda: None, "neo4j": _fail})
    res = TestClient(main.app).get("/api/health")
    assert res.status_code == 503
    assert res.json()["checks"] == {"postgres": "ok", "neo4j": "unavailable"}
    assert "secret" not in res.text and "host" not in res.text


def test_health_treats_a_slow_dependency_as_unavailable(monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(main, "HEALTH_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(main, "DEPENDENCY_CHECKS", {"postgres": lambda: gate.wait(2), "neo4j": lambda: None})
    try:
        res = TestClient(main.app).get("/api/health")
    finally:
        gate.set()
    assert res.status_code == 503 and res.json()["checks"]["postgres"] == "unavailable"


def test_postgres_connection_failure_becomes_503_with_guidance():
    route = "/__test_db_down"

    @main.app.get(route)
    def _down():
        raise OperationalError("SELECT 1", {}, ConnectionError("password authentication failed for user x"))

    try:
        res = TestClient(main.app).get(route)
    finally:
        main.app.router.routes = [r for r in main.app.router.routes if getattr(r, "path", None) != route]
    assert res.status_code == 503
    assert res.json() == {"detail": "서비스 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."}
    assert "password" not in res.text
