# SPDX-License-Identifier: AGPL-3.0-only
"""pipeline/utils/public_sites.py and migration 0020: one spelling of "this site is shown".

The predicate is evaluated in a real SQL engine (SQLite supports ``IS DISTINCT FROM`` since
3.39) because its whole point is the NULL case: ``scope_status <> 'retired'`` is NULL, not
true, for a NULL row, so that spelling would hide every one of the ~1.76M sites nobody has
assessed. A string comparison in a test cannot show that; an engine does.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from pipeline.utils.public_sites import (
    D57_STAGED_PREFIX,
    D57_UNDONE_PREFIX,
    RETIRED,
    SCOPE_STATUSES,
    curated_page,
    d57_staged,
    d57_undone,
    duplicate_survivor_id,
    is_retired,
    journal_join,
    last_change,
    not_retired,
)

MIGRATION = (
    Path(__file__).resolve().parents[2] / "migrations" / "0020_unified_sites_scope_status.sql"
)


@pytest.fixture
def engine() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE unified_sites (id TEXT, scope_status TEXT)")
    conn.executemany(
        "INSERT INTO unified_sites VALUES (?, ?)",
        [("never", None), ("kept", "in_scope"), ("open", "pending"), ("gone", "retired")],
    )
    return conn


def _ids(conn: sqlite3.Connection, where: str) -> set[str]:
    return {row[0] for row in conn.execute(f"SELECT id FROM unified_sites u WHERE {where}")}  # noqa: S608


def test_not_retired_shows_null_in_scope_and_pending_and_hides_retired(engine):
    assert _ids(engine, not_retired()) == {"never", "kept", "open"}
    assert _ids(engine, not_retired("u")) == {"never", "kept", "open"}


def test_the_naive_spelling_would_hide_every_unassessed_site(engine):
    """Why IS DISTINCT FROM: `<>` drops the NULL row - i.e. every site nobody assessed."""
    assert _ids(engine, "scope_status <> 'retired'") == {"kept", "open"}
    assert "IS DISTINCT FROM" in not_retired()


def test_is_retired_is_the_exact_complement(engine):
    shown = _ids(engine, not_retired())
    retired = _ids(engine, is_retired())
    assert retired == {"gone"}
    assert shown | retired == {"never", "kept", "open", "gone"}
    assert not shown & retired


@pytest.fixture
def staged_engine() -> sqlite3.Connection:
    """Rows of every scope state, with and without the staged reason (orchestrator decision O12)."""
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA case_sensitive_like = ON")  # Postgres' LIKE is case-sensitive
    conn.execute("CREATE TABLE unified_sites (id TEXT, scope_status TEXT, scope_reason TEXT)")
    conn.executemany(
        "INSERT INTO unified_sites VALUES (?, ?, ?)",
        [
            ("staged", "retired", f"{D57_STAGED_PREFIX} inserted hidden by the insert lane"),
            ("retired-no-reason", "retired", None),
            ("retired-window", "retired", "outside the time window"),
            ("retired-undone", "retired", "D57 insert undone (x-rollback): retired"),
            ("retired-other-case", "retired", "d57 STAGED: not the lane's spelling"),
            ("shown-again", "in_scope", f"{D57_STAGED_PREFIX} a reason nobody replaced"),
            ("never", None, None),
        ],
    )
    return conn


def test_d57_staged_is_a_retired_row_with_the_staged_reason(staged_engine):
    assert _ids(staged_engine, d57_staged()) == {"staged"}
    assert _ids(staged_engine, d57_staged("u")) == {"staged"}


def test_leaving_the_staged_rows_out_keeps_every_other_retired_row(staged_engine):
    """The NULL trap again: a retired row without a reason must survive `NOT (staged)`, or a reader
    that skips the staged rows (IndexNow's removed pages) silently loses real retirements."""
    others = _ids(staged_engine, f"{is_retired('u')} AND NOT {d57_staged('u')}")
    assert others == {"retired-no-reason", "retired-window", "retired-undone", "retired-other-case"}
    assert _ids(staged_engine, f"NOT {d57_staged('u')}") == others | {"shown-again", "never"}


def test_d57_undone_is_a_retired_row_with_the_undos_reason(staged_engine):
    """The insert's undo keeps the row retired under its own reason: no staged row any more, and
    a reader that leaves the undone rows out keeps the retired row without a reason too."""
    assert _ids(staged_engine, d57_undone()) == {"retired-undone"}
    assert _ids(staged_engine, d57_undone("u")) == {"retired-undone"}
    others = _ids(staged_engine, f"{is_retired('u')} AND NOT {d57_undone('u')}")
    assert others == {"staged", "retired-no-reason", "retired-window", "retired-other-case"}


def test_the_staged_prefix_is_safe_in_a_like_pattern():
    for prefix, predicate in ((D57_STAGED_PREFIX, d57_staged), (D57_UNDONE_PREFIX, d57_undone)):
        assert not set(prefix) & set("%_'\\")
        assert f"LIKE '{prefix}%'" in predicate()
    assert not D57_UNDONE_PREFIX.startswith(D57_STAGED_PREFIX)


@pytest.mark.parametrize("alias", ["us; DROP TABLE x", "u.id", "1us", "u s"])
def test_an_alias_that_is_not_an_identifier_is_refused(alias):
    with pytest.raises(ValueError):
        not_retired(alias)


def test_last_change_takes_the_later_of_the_row_and_its_journal():
    expr = last_change("u")
    assert expr == "GREATEST(COALESCE(u.updated_at, u.created_at), jlast.applied_at)"
    join = journal_join("u")
    assert join.startswith("LEFT JOIN (SELECT site_id_ref, MAX(applied_at AT TIME ZONE 'UTC')")
    assert join.endswith("jlast ON jlast.site_id_ref = u.id")


def test_the_migration_enforces_exactly_the_module_vocabulary():
    sql = MIGRATION.read_text(encoding="utf-8")
    match = re.search(r"scope_status IN \(([^)]*)\)", sql)
    assert match is not None
    enforced = {token.strip().strip("'") for token in match.group(1).split(",")}
    assert enforced == set(SCOPE_STATUSES)
    assert RETIRED in enforced


def test_the_migration_adds_nullable_columns_without_a_default_or_backfill():
    """NULL means 'never assessed = shown'. A DEFAULT would rewrite 1.76M rows and assert a
    judgement nobody made; an UPDATE would do the same."""
    sql = MIGRATION.read_text(encoding="utf-8")
    code = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert "ADD COLUMN IF NOT EXISTS scope_status TEXT'" in code
    assert "ADD COLUMN IF NOT EXISTS scope_reason TEXT'" in code
    assert "DEFAULT" not in code.upper()
    assert "UPDATE UNIFIED_SITES" not in code.upper()


def test_the_check_is_added_not_valid_and_validated_outside_that_transaction():
    """VALIDATE inside the ADD's transaction would scan 1.76M rows under ACCESS EXCLUSIVE."""
    sql = MIGRATION.read_text(encoding="utf-8")
    code = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    assert "NOT VALID" in code
    first_commit = code.index("COMMIT;")
    validate = code.index("VALIDATE CONSTRAINT unified_sites_scope_status_vocab")
    assert validate > first_commit
    # the self-test reads the catalog and aborts the migration when the check is missing
    assert "SELFTEST FAILED: unified_sites_scope_status_vocab does not exist" in code
    assert "convalidated" in code


def test_the_self_test_aborts_on_each_broken_catalog_state():
    """Each of the self-test's three checks raises, after the VALIDATE: a missing constraint,
    an unvalidated one, and one with another vocabulary. The unit suite has no PostgreSQL to run
    the DO block against (AGENTS.md), so the branches are pinned one by one - deleting any of
    them turns this red."""
    sql = MIGRATION.read_text(encoding="utf-8")
    selftest = sql[sql.index("ALTER TABLE unified_sites VALIDATE CONSTRAINT") :]
    assert re.search(
        r"SELECT pg_get_constraintdef\(oid\), convalidated\s+INTO v_def, v_valid\s+"
        r"FROM pg_constraint\s+WHERE conrelid = 'unified_sites'::regclass\s+"
        r"AND conname\s+= 'unified_sites_scope_status_vocab';",
        selftest,
    )
    assert re.search(
        r"IF v_def IS NULL THEN\s+RAISE EXCEPTION 'SELFTEST FAILED: "
        r"unified_sites_scope_status_vocab does not exist';\s+END IF;",
        selftest,
    )
    assert re.search(
        r"IF NOT v_valid THEN\s+RAISE EXCEPTION 'SELFTEST FAILED: "
        r"unified_sites_scope_status_vocab is not validated';\s+END IF;",
        selftest,
    )
    vocabulary = re.search(
        r"IF (v_def NOT LIKE [^;]*?) THEN\s+"
        r"RAISE EXCEPTION 'SELFTEST FAILED: unexpected scope vocabulary: %', v_def;\s+END IF;",
        selftest,
        re.DOTALL,
    )
    assert vocabulary is not None
    checked = set(re.findall(r"v_def NOT LIKE '%''(\w+)''%'", vocabulary.group(1)))
    assert checked == set(SCOPE_STATUSES)
    assert vocabulary.group(1).count(" OR ") == len(SCOPE_STATUSES) - 1


def test_curated_page_is_the_curated_rule_plus_the_scope_filter():
    assert curated_page("u") == (
        "u.source_id = 'ancient_nerds' AND u.country IS NOT NULL AND u.country != '' "
        "AND u.scope_status IS DISTINCT FROM 'retired'"
    )


def test_every_page_advertiser_uses_the_one_curated_rule():
    """Sitemap, SSR hubs/pages, IndexNow, the homepage hub list and the hero counter must
    agree on which pages exist - a mismatch advertises 404/410s or hides real pages."""
    from api.routes import sitemap, sites_html
    from api.services import site_stats
    from pipeline import indexnow, static_exporter

    assert sites_html._CURATED_WHERE == curated_page()
    assert sitemap._CURATED_SHOWN == curated_page("u")
    assert indexnow._CURATED_SHOWN == curated_page("u")
    assert static_exporter._CURATED_PAGE == curated_page()
    assert curated_page() in site_stats._CURATED_COUNTRIES_SQL.text


SURVIVOR = "ed186ea9-9ed1-415d-828b-97d9f21401d2"


def test_the_survivor_of_a_duplicate_retirement_is_its_uuid():
    assert duplicate_survivor_id(f"duplicate_of:{SURVIVOR}") == SURVIVOR


@pytest.mark.parametrize(
    "reason",
    [
        None,
        "",
        "out of the E3 window",
        "duplicate_of:",
        "duplicate_of:ed186ea9",
        f"duplicate_of:{SURVIVOR} (Chiapa)",
        f" duplicate_of:{SURVIVOR}",
        f"duplicate_of:{SURVIVOR.upper()}",
        f"duplicate_of:{SURVIVOR}\n",
    ],
)
def test_any_other_reason_names_no_survivor(reason):
    assert duplicate_survivor_id(reason) is None
