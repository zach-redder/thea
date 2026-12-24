"""The shared integration fixtures (root conftest.py) give tests a real, isolated
Postgres + pgvector and Redis. See docs/decisions/0011-native-dev-services.md."""

import pytest
from redis import Redis
from sqlalchemy import text
from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration


def test_test_database_has_migrations_and_pgvector(db_session: Session) -> None:
    assert db_session.execute(text("SELECT current_database()")).scalar_one() == "thea_test"
    assert db_session.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar_one()
    tables = set(
        db_session.execute(text("SELECT table_schema || '.' || table_name FROM information_schema.tables")).scalars()
    )
    assert {"public.schema_registry", "thea.config"} <= tables


def test_test_database_runs_in_utc(db_session: Session) -> None:
    assert db_session.execute(text("SHOW timezone")).scalar_one() == "UTC"


# These two run in order: the first writes and commits, the second must not see it,
# because each test's work is rolled back (commits become savepoint releases).
def test_db_session_writes_are_visible_within_the_test(db_session: Session) -> None:
    db_session.execute(text("CREATE TABLE public.fixture_probe (n INTEGER)"))
    db_session.execute(text("INSERT INTO public.fixture_probe VALUES (1)"))
    db_session.commit()
    assert db_session.execute(text("SELECT count(*) FROM public.fixture_probe")).scalar_one() == 1


def test_db_session_is_rolled_back_between_tests(db_session: Session) -> None:
    exists = db_session.execute(text("SELECT to_regclass('public.fixture_probe')")).scalar_one()
    assert exists is None


def test_redis_client_is_isolated_and_supports_ttl(redis_client: Redis) -> None:
    assert redis_client.dbsize() == 0
    redis_client.set("session:probe", "x", ex=30)
    ttl = redis_client.ttl("session:probe")
    assert 0 < ttl <= 30


def test_redis_client_is_flushed_between_tests(redis_client: Redis) -> None:
    assert redis_client.exists("session:probe") == 0
