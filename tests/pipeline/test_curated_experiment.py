# SPDX-License-Identifier: AGPL-3.0-only
from datetime import UTC, datetime, timedelta

from pipeline.curated_experiment import summarize, window


def row(event=None, visit=1, **data):
    now = datetime(2026, 12, 1, tzinfo=UTC)
    return {
        "event_type": 1 if not event else 2,
        "event_name": event,
        "session_id": "secret-session",
        "created_at": now,
        "visit_id": visit,
        "url_path": "/",
        "referrer_domain": "www.google.com",
        "os": "iOS",
        "device": "mobile",
        "browser": "Safari",
        "language": "de",
        "screen": "390x844",
        "session_created": now - timedelta(seconds=1),
        "data": data,
    }


def test_frozen_funnel_requires_distinct_curated_ids_and_a_real_action():
    first = row("site_open", source="ancient_nerds", site="a")
    events = [
        row(),
        first,
        first,
        row("site_open", source="other", site="b"),
        row("comparison_seen"),
        row("comparison_seen"),
        row("comparison_restore"),
        row("comparison_follow"),
        row("comparison_copy"),
        row("share", method="failed"),
        row(visit=2),
        row("site_open", 2, source="ancient_nerds", site="a"),
        row("site_open", 2, source="ancient_nerds", site="b"),
        row("share", 2, method="shared"),
        row("comparison_source", 3),
    ]
    report = summarize(events)
    assert report["referred"]["visits"] == 2
    assert report["referred"]["one"] == 2
    assert report["referred"]["two"] == report["referred"]["two_action"] == 1
    assert report["all"]["comparison_seen"] == 1
    assert report["all"]["comparison_follow"] == 1
    assert report["all"]["comparison_open"] == 0
    assert report["all"]["comparison_source"] == 0
    assert "secret-session" not in str(report)


def test_restoring_or_copying_a_comparison_alone_cannot_lift_old_measure():
    report = summarize(
        [
            {**row(), "referrer_domain": None},
            row("site_open", site="a", source="ancient_nerds"),
            row("site_open", site="b", source="ancient_nerds"),
            row("comparison_restore"),
            row("comparison_copy"),
            row("share", method="cancelled"),
        ]
    )
    assert report["all"]["two"] == 1
    assert report["all"]["two_action"] == 0
    assert report["referred"]["visits"] == 0


def test_window_excludes_the_current_partial_day():
    start, end = window("2026-12-15")
    assert start.isoformat() == "2026-11-17T00:00:00+00:00"
    assert end - start == timedelta(days=28)
