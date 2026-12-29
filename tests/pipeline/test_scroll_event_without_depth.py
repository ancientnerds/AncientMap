# SPDX-License-Identifier: AGPL-3.0-only
"""The tracker endpoint is public. One incomplete event must not take every session figure down."""

from datetime import UTC, datetime

import pytest
from loguru import logger

from pipeline import stats_analysis as stats

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _event(session, event_type, name=None, data=None):
    return {
        "session_id": session,
        "session_created": NOW,
        "created_at": NOW,
        "visit_id": session,
        "os": None,
        "screen": session,
        "language": None,
        "url_path": "/news-archive/a-story",
        "event_type": event_type,
        "event_name": name,
        "data": data,
    }


def _visit(session, *depths):
    """One story page read by a visitor who scrolled. SQL_SESSION_EVENTS sends depths as text."""
    scrolls = [_event(session, 2, "scroll_depth", data) for data in depths]
    return [_event(session, 1), *scrolls]


UNKNOWN = [None, {"page": "story"}, {"page": "story", "depth": None}, {"depth": ""}]


@pytest.mark.parametrize("data", UNKNOWN)
def test_a_missing_depth_stays_unknown_and_the_other_sessions_count(data):
    rows = [*_visit("broken", data), *_visit("shallow", {"depth": "10"})]
    messages = []
    sink = logger.add(messages.append, format="{message}")
    try:
        sessions = stats.sessions_from_rows(rows)
    finally:
        logger.remove(sink)
    assert {s.id: s.depth for s in sessions} == {"broken": None, "shallow": 10}
    assert all(s.human for s in sessions)
    assert len(messages) == 1 and messages[0].startswith("1 scroll_depth event")
    # Not a zero: the visitor scrolled, how far is unknown. Only the measured one is a bounce.
    (bounce,) = stats.problems(sessions, not_found=[], vitals=[], errors=[])
    assert (bounce["kind"], bounce["score"]) == ("shallow_exit", 1)


@pytest.mark.parametrize("order", [1, -1])
def test_a_known_mark_does_not_hide_a_missing_one(order):
    rows = _visit("mixed", *[{"depth": "10"}, {"page": "story"}][::order])
    (session,) = stats.sessions_from_rows(rows)
    assert session.depth is None


def test_a_session_without_a_scroll_event_has_the_depth_zero():
    (session,) = stats.sessions_from_rows(_visit("still"))
    assert session.depth == 0
