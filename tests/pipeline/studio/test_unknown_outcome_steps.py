"""The adoption procedure must find a committed write that a later write followed.

theo_publish recognises only the paper's newest journal row as already applied. Sending the
bytes of an older row again writes them a second time (docs/procedures/THEO_PUBLISHING.md).
"""

import re
import sqlite3

import pytest

from pipeline.studio.paper import publish

REQ = "11111111-2222-4333-8444-555555555555"
OTHER_PAPER = "99999999-2222-4333-8444-555555555555"
SENT = "a" * 64
LATER = "b" * 64


def _rows_the_operator_sees(steps: str, journal: list[tuple[str, str]]) -> list[tuple]:
    """Run every query the steps print against a journal of (request id, sha256) rows."""
    db = sqlite3.connect(":memory:")
    db.execute(
        "CREATE TABLE theo_paper_publications (id INTEGER PRIMARY KEY, request_id TEXT, "
        "action TEXT, slug TEXT, bundle_sha256 TEXT, side_effects TEXT)"
    )
    db.executemany(
        "INSERT INTO theo_paper_publications (request_id, action, slug, bundle_sha256) "
        "VALUES (?, 'correct', 'the-paper', ?)",
        journal,
    )
    queries = re.findall(r'\\"(SELECT .*?)\\"', steps)
    assert queries, "the steps print no query"
    return [row for query in queries for row in db.execute(query)]


@pytest.mark.parametrize(("sent_bundle", "first_publish"), [(True, True), (False, False)])
def test_a_committed_write_is_found_behind_a_later_one(sent_bundle, first_publish):
    steps = publish.unknown_outcome_steps(
        REQ, SENT, sent_bundle=sent_bundle, first_publish=first_publish
    )
    seen = _rows_the_operator_sees(steps, [(REQ, SENT), (REQ, LATER)])
    assert SENT in [row[3] for row in seen]


def test_another_newest_row_is_no_proof_that_nothing_committed():
    steps = publish.unknown_outcome_steps(REQ, SENT, sent_bundle=False, first_publish=False)
    assert "another sha256, nothing committed" not in steps
    assert "a row means this write committed before another one" in steps
    assert "no row means nothing committed: run it again from the dry run" in steps


def test_a_write_that_never_committed_shows_no_row_of_this_paper():
    steps = publish.unknown_outcome_steps(REQ, SENT, sent_bundle=False, first_publish=False)
    seen = _rows_the_operator_sees(steps, [(OTHER_PAPER, SENT), (REQ, LATER)])
    assert [row[3] for row in seen] == [LATER]  # only the newest row, sent by someone else
