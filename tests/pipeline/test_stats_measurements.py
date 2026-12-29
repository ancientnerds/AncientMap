# SPDX-License-Identifier: AGPL-3.0-only
"""Absent measurements must not become zeroes on the dashboard or in its digest."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from pipeline import stats_analysis as stats
from pipeline import umami_db

NOW = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize("website_id", ["", "  "])
def test_missing_tracker_id_stops_the_query_before_connecting(monkeypatch, website_id):
    engine = MagicMock()
    monkeypatch.setattr(umami_db, "engine", engine)
    monkeypatch.setattr(umami_db, "WEBSITE_ID", website_id)
    with pytest.raises(RuntimeError, match="VITE_UMAMI_WEBSITE_ID"):
        umami_db.fetch(umami_db.SQL_MAP, NOW - timedelta(days=1), NOW)
    engine.assert_not_called()


def test_only_measured_zero_searches_are_reported_as_empty():
    rows = [
        {"label": "unknown", "results": None, "n": 12},
        {"label": "empty", "results": Decimal(0), "n": 3},
        {"label": "found", "results": Decimal(1), "n": 1},
    ]
    problems = stats.problems([], not_found=[], vitals=[], errors=[], searches=rows)
    assert [(p["label"], p["score"]) for p in problems] == [("empty", 3)]


def test_scroll_event_without_a_depth_is_not_a_zero_depth_bounce():
    row = {
        "session_id": "reader",
        "session_created": NOW,
        "created_at": NOW,
        "visit_id": "visit",
        "os": None,
        "screen": None,
        "language": None,
        "url_path": "/news-archive/a-story",
        "event_type": 2,
        "event_name": "scroll_depth",
        "data": {"page": "story"},
    }
    page = {**row, "event_type": 1, "event_name": None, "data": None}
    with pytest.raises(KeyError, match="depth"):
        stats.reading_funnel([page, row])
    # The other panels fold the same rows. They keep the session, its depth stays unknown.
    (session,) = sessions = stats.sessions_from_rows([page, row])
    assert session.human and session.depth is None
    assert stats.problems(sessions, not_found=[], vitals=[], errors=[]) == []
