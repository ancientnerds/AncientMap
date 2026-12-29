# SPDX-License-Identifier: AGPL-3.0-only
"""A large source takes longer to delete than one statement may run on this connection."""

import pytest
from sqlalchemy import event

from tests.postgres.test_loader_transaction import job as job

pytestmark = pytest.mark.integration


@pytest.fixture
def limited(pg_engine, job):
    """Every transaction starts with a statement limit, as pipeline.database sets one."""

    @event.listens_for(pg_engine, "begin")
    def connection_limit(conn):
        conn.exec_driver_sql("SET LOCAL statement_timeout = '300ms'")

    return job


def test_a_delete_that_outlasts_the_statement_limit_still_replaces_the_source(pg_engine, limited):
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE FUNCTION slow_delete() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN PERFORM pg_sleep(0.6); RETURN OLD; END $$;
            CREATE TRIGGER large_source BEFORE DELETE ON unified_sites
                FOR EACH ROW EXECUTE FUNCTION slow_delete();
        """)
    limited.run.load_all("first")
    assert limited.read()[0][1:4] == ("New site", "first", 1)


@pytest.mark.timeout(20)
def test_a_blocked_delete_waits_no_longer_than_the_statement_limit(pg_engine, limited):
    before = limited.read()
    with pg_engine.connect() as busy:
        busy.exec_driver_sql("SELECT id FROM unified_sites WHERE source_id='first' FOR UPDATE")
        with pytest.raises(RuntimeError, match="first"):
            limited.run.load_all("first")
        assert "lock timeout" in limited.run.stats["first"]["error"]
        assert limited.read() == before
