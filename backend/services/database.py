import os
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv
from sqlalchemy import MetaData, Table, create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env", override=False)

required = ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"]
missing = [key for key in required if not os.getenv(key)]

if missing:
    raise RuntimeError(
        f"PostgreSQL 연결 환경변수가 없습니다: {', '.join(missing)}"
    )

database_url = URL.create(
    drivername="postgresql+psycopg",
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    host=os.environ["DB_HOST"],
    port=int(os.environ["DB_PORT"]),
    database=os.environ["DB_NAME"],
)

engine = create_engine(
    database_url,
    pool_pre_ping=True,
    connect_args={"connect_timeout": 10},
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass


_reflected = MetaData()
_reflect_lock = Lock()


def reflected_table(name: str) -> Table:
    """Reflect an existing table on first use and reuse it.

    Import must not open a DB connection: the API process and offline tests can load
    modules while the database is unavailable; the first query reports the error.
    """
    with _reflect_lock:
        table = _reflected.tables.get(name)
        if table is None:
            table = Table(name, _reflected, autoload_with=engine)
        return table
