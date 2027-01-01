import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from api.auth import router as auth_router
from api.auth import users_router
from api.profile import router as profile_router
from api.chat import router as chat_router
from api.simulation import router as simulation_router
from api.catalog import router as catalog_router

load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)

is_production = os.getenv("APP_ENV", "development").lower() == "production"

origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
]

app = FastAPI(
    title="Youth Finance API",
    version="0.1.0",
    docs_url=None if is_production else "/docs",
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
)

# Register authentication routes
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(profile_router)
app.include_router(chat_router)
app.include_router(simulation_router)
app.include_router(catalog_router)


logger = logging.getLogger(__name__)

# 배포 스크립트는 이 API가 응답하지 않으면 이전 이미지로 되돌린다. DB 연결까지 확인해야
# DB 접속 설정이 잘못된 배포를 알아챌 수 있다. 응답에는 어느 연결이 안 되는지만 담는다.
HEALTH_TIMEOUT_SECONDS = 5
_health_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="health")


def _check_postgres() -> None:
    from sqlalchemy import text

    from services.database import engine

    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))


def _check_neo4j() -> None:
    from agent.node_agents.search.retrieval import default_searcher

    default_searcher().driver.verify_connectivity()


DEPENDENCY_CHECKS = {"postgres": _check_postgres, "neo4j": _check_neo4j}


@app.get("/api/health")
def health():
    futures = {name: _health_pool.submit(check) for name, check in DEPENDENCY_CHECKS.items()}
    checks = {}
    for name, future in futures.items():
        try:
            future.result(timeout=HEALTH_TIMEOUT_SECONDS)
            checks[name] = "ok"
        except Exception as exc:  # 연결 실패·시간 초과·설정 누락 모두 '사용 불가'로만 알린다.
            logger.warning("Health check failed: %s (%s)", name, type(exc).__name__)
            checks[name] = "unavailable"
    healthy = all(value == "ok" for value in checks.values())
    body = {
        "status": "ok" if healthy else "degraded",
        "service": "youth-finance-api",
        "checks": checks,
    }
    return body if healthy else JSONResponse(status_code=503, content=body)


@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, exc: OperationalError):
    # PostgreSQL 연결 실패를 안내 없는 500 대신 503으로 알린다. 접속 정보와 오류 원문은 로그에만 남긴다.
    logger.warning("PostgreSQL unavailable on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=503,
        content={"detail": "서비스 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."},
    )
