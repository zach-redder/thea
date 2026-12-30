"""Shared pytest fixtures: a real, throwaway Postgres + pgvector and Redis.

Locally these are the native dev services (`just services-up`, ADR 0011); in CI
they're GitHub Actions service containers. Tests that use them are marked
`integration`. When the servers aren't reachable they skip locally (with a hint)
but fail in CI, so a broken CI setup can't pass silently.

Isolation:
- Postgres: one `thea_test` database per test session, rebuilt from
  packages/thea-db/migrations. Each test runs inside an outer transaction
  that's rolled back; `session.commit()` only releases a savepoint.
- Redis: a dedicated logical DB (15 by default), flushed before and after each test.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import Engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from thea_db.db import make_engine

REPO_ROOT = Path(__file__).resolve().parent
MIGRATIONS_DIR = REPO_ROOT / "packages" / "thea-db" / "migrations"

TEST_DATABASE_URL = os.environ.get("THEA_TEST_DATABASE_URL", "postgresql://thea:thea@localhost:5433/thea_test")
TEST_REDIS_URL = os.environ.get("THEA_TEST_REDIS_URL", "redis://127.0.0.1:6379/15")
CONNECT_TIMEOUT_S = 3


def _unavailable(what: str, err: Exception) -> None:
    message = f"{what} not reachable ({err}). Start it with `just services-up`."
    if os.environ.get("CI"):
        pytest.fail(message)
    pytest.skip(message)


def _libpq_url(url: str) -> str:
    # SQLAlchemy-style driver suffixes (postgresql+psycopg://) aren't valid libpq URLs.
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """URL of a freshly migrated `thea_test` database, dropped at the end of the session."""
    url = make_url(TEST_DATABASE_URL)
    db_name = url.database
    assert db_name and db_name != "thea", "refusing to use a non-test database for tests"
    admin_url = _libpq_url(url.set(database="postgres").render_as_string(hide_password=False))

    try:
        admin = psycopg.connect(admin_url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S)
    except psycopg.OperationalError as err:
        _unavailable("Test Postgres", err)
        raise  # unreachable; keeps type checkers happy

    with admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db_name)))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))

    test_url = _libpq_url(TEST_DATABASE_URL)
    with psycopg.connect(test_url) as conn:
        for migration in sorted(MIGRATIONS_DIR.glob("*.sql")):
            conn.execute(migration.read_text(encoding="utf-8"))  # type: ignore[arg-type]  # trusted repo SQL

    yield test_url

    with psycopg.connect(admin_url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db_name)))


@pytest.fixture(scope="session")
def db_engine(pg_url: str) -> Iterator[Engine]:
    engine = make_engine(pg_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    """A session whose work (commits included) is rolled back after the test."""
    connection = db_engine.connect()
    outer = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture
def db_session_factory(db_session: Session) -> sessionmaker[Session]:
    """A factory for code that opens its own sessions; everything joins db_session's rolled-back transaction.

    Every session shares one connection here (production has a pool), so code that runs sessions
    concurrently in threads (asyncio.gather + to_thread) must take turns: a session holds the lock
    from creation until close.
    """
    lock = threading.RLock()

    class TurnTakingSession(Session):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            lock.acquire()
            self._holds_lock = True
            super().__init__(*args, **kwargs)

        def close(self) -> None:
            try:
                super().close()
            finally:
                if getattr(self, "_holds_lock", False):
                    self._holds_lock = False
                    lock.release()

    return sessionmaker(
        bind=db_session.connection(),
        class_=TurnTakingSession,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )


@pytest.fixture(scope="session")
def redis_url() -> str:
    client = Redis.from_url(TEST_REDIS_URL, socket_connect_timeout=CONNECT_TIMEOUT_S)
    try:
        client.ping()
    except RedisConnectionError as err:
        _unavailable("Test Redis", err)
    finally:
        client.close()
    return TEST_REDIS_URL


@pytest.fixture
def redis_client(redis_url: str) -> Iterator[Redis]:
    """A client on the dedicated test DB, empty at the start and end of each test."""
    client = Redis.from_url(redis_url, decode_responses=True)
    client.flushdb()
    try:
        yield client
    finally:
        client.flushdb()
        client.close()
