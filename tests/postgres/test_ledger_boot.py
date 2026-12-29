# SPDX-License-Identifier: AGPL-3.0-only
"""Replay Lyra's actual credit SQL on PostgreSQL, independently of PostGIS."""

from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from tests.pipeline.test_boot_ddl import _boot_lyra, _lyra_bare

pytestmark = pytest.mark.integration
MIGRATION = Path(__file__).resolve().parents[2] / "migrations/0033_repeatable_credit_grants.sql"
OBSOLETE_INDEX = (
    "CREATE UNIQUE INDEX uq_credit_grants_one_time ON credit_grants (user_id,reason) "
    "WHERE grant_period IS NULL"
)


def _boot_credit_sql(conn, catalog):
    """The catalog fixture provides the rest of the startup schema, never the data."""
    boot = _boot_lyra(catalog)
    for event in boot.events:
        if event[0] == "sql" and "credit_grants" in event[1]:
            conn.exec_driver_sql(event[1])
    return boot.catalog


def _credit_table(conn, *, with_period=True):
    conn.exec_driver_sql(
        "CREATE TABLE credit_grants (user_id integer, reason text, amount integer, "
        "created_at timestamp default clock_timestamp())"
    )
    if with_period:
        conn.exec_driver_sql("ALTER TABLE credit_grants ADD COLUMN grant_period varchar(10)")


def test_lyra_does_not_merge_or_relabel_repeated_ledger_events(pg_engine):
    with pg_engine.begin() as conn:
        _credit_table(conn)
        conn.exec_driver_sql("""
            INSERT INTO credit_grants (user_id, reason, amount, grant_period, created_at) VALUES
            (1, 'card_pack_common', -20, NULL, '2026-03-01'),
            (1, 'card_pack_common', -20, NULL, '2026-03-02'),
            (1, 'card_pack_common', -20, 'one_time', '2026-02-01'),
            (1, 'og_role', 1000, NULL, '2026-01-01')
        """)
        query = "SELECT * FROM credit_grants ORDER BY created_at"
        before = conn.exec_driver_sql(query).all()
        catalog = _boot_credit_sql(conn, _lyra_bare())
        _boot_credit_sql(conn, catalog)
        assert conn.exec_driver_sql(query).all() == before


def test_repeated_stakes_survive_two_boots(pg_engine):
    with pg_engine.begin() as conn:
        _credit_table(conn)
        catalog = _boot_credit_sql(conn, _lyra_bare())
        for _ in range(2):
            conn.exec_driver_sql(
                "INSERT INTO credit_grants (user_id,reason,amount) "
                "VALUES (1,'card_battle_stake_escrow',-20)"
            )
        _boot_credit_sql(conn, catalog)
        assert (
            conn.exec_driver_sql(
                "SELECT sum(amount) FROM credit_grants WHERE grant_period IS NULL"
            ).scalar_one()
            == -40
        )


@pytest.mark.parametrize("period", ["one_time", "2026-02.1"])
def test_periods_fit_a_fresh_column_and_are_still_unique(pg_engine, period):
    with pg_engine.begin() as conn:
        _credit_table(conn, with_period=False)
        _boot_credit_sql(conn, _lyra_bare())
        grant = (
            "INSERT INTO credit_grants (user_id,reason,amount,grant_period) VALUES (1,'role',10,%s)"
        )
        conn.exec_driver_sql(grant, (period,))
        with (
            pytest.raises(IntegrityError, match="uq_credit_grants_user_reason_period"),
            conn.begin_nested(),
        ):
            conn.exec_driver_sql(grant, (period,))


def test_upgrade_removes_only_the_obsolete_blanket_index(pg_engine):
    with pg_engine.begin() as conn:
        _credit_table(conn)
        conn.exec_driver_sql(
            "ALTER TABLE credit_grants ADD CONSTRAINT uq_credit_grants_user_reason_period "
            "UNIQUE(user_id,reason,grant_period)"
        )
        conn.exec_driver_sql(OBSOLETE_INDEX)
        purchase = (
            "INSERT INTO credit_grants (user_id,reason,amount) VALUES (1,'card_pack_common',-20)"
        )
        conn.exec_driver_sql(purchase)
        with pytest.raises(IntegrityError, match="uq_credit_grants_one_time"), conn.begin_nested():
            conn.exec_driver_sql(purchase)
        for _ in range(2):
            conn.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))
        conn.exec_driver_sql(purchase)
        assert conn.exec_driver_sql("SELECT count(*) FROM credit_grants").scalar_one() == 2
        grant = "INSERT INTO credit_grants (user_id,reason,amount,grant_period) VALUES (1,'role',10,'one_time')"
        conn.exec_driver_sql(grant)
        with (
            pytest.raises(IntegrityError, match="uq_credit_grants_user_reason_period"),
            conn.begin_nested(),
        ):
            conn.exec_driver_sql(grant)


def test_a_start_of_the_old_lyra_after_the_migration_does_not_block_later_purchases(pg_engine):
    # The deploy applies 0033 while the old Lyra still serves. When that container restarts, its
    # boot creates the index again, and a migration never runs twice.
    with pg_engine.begin() as conn:
        _credit_table(conn)
        conn.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))
        conn.exec_driver_sql(OBSOLETE_INDEX)
        catalog = _lyra_bare()
        catalog.indexes["uq_credit_grants_one_time"] = "credit_grants"
        _boot_credit_sql(conn, _boot_credit_sql(conn, catalog))
        for _ in range(2):
            conn.exec_driver_sql(
                "INSERT INTO credit_grants (user_id,reason,amount) VALUES (1,'card_pack_common',-20)"
            )
