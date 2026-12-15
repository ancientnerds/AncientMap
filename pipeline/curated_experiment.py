# SPDX-License-Identifier: AGPL-3.0-only
"""Visit counts for the curated pilot. Usage: python -m pipeline.curated_experiment 2026-12-15.

The date is exclusive, in UTC. No visit identifiers, search text or individual
event properties leave the aggregation. Use the same 28 complete days and the
same bot exclusions for each comparison. One visit can see multiple offers.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from pipeline import stats_analysis as stats
from pipeline import umami_db

_EVENTS = (
    "comparison_available",
    "comparison_seen",
    "comparison_open",
    "comparison_follow",
    "comparison_restore",
    "comparison_source",
    "comparison_copy",
    "comparison_story",
    "comparison_story_seen",
    "local_bookmark_saved",
)


def window(until: str) -> tuple[datetime, datetime]:
    end = datetime.combine(date.fromisoformat(until), time.min, UTC)
    return end - timedelta(days=28), end


def summarize(rows: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Fold SQL_SESSION_EVENTS, ordered by session and time, into visits with a page view."""
    valid = {s.id for s in stats.sessions_from_rows(rows) if not s.machine and not s.cluster}
    visits = defaultdict(list)
    for row in rows:
        if row["session_id"] in valid:
            visits[row["session_id"], row["visit_id"]].append(row)
    report = defaultdict(Counter)
    for key in ("all", "referred"):
        report[key].update(visits=0, one=0, two=0, two_action=0, **dict.fromkeys(_EVENTS, 0))

    for visit in visits.values():
        entry = next((r for r in visit if r["event_type"] == 1), None)
        if entry is None:
            continue
        source = stats.source_family(entry.get("referrer_domain"), entry.get("utm_source"))
        page = stats.page_type(entry["url_path"] or "/")
        events = {r["event_name"] for r in visit}
        sites = set()
        # Freeze the original measure. A panel appearing or expanding is never a site_open.
        action = bool(events.intersection(("search", "filter_toggle", "outbound_click")))
        for row in visit:
            data = row.get("data") or {}
            if (
                row["event_name"] == "site_open"
                and data.get("source") == "ancient_nerds"
                and data.get("site")
            ):
                sites.add(data["site"])
            if row["event_name"] == "share" and data.get("method") in ("shared", "copied"):
                action = True
        metrics = dict(
            visits=1,
            one=int(bool(sites)),
            two=int(len(sites) >= 2),
            two_action=int(len(sites) >= 2 and action),
            **{name: int(name in events) for name in _EVENTS},
        )
        report["all"].update(metrics)
        if source in ("google", "search", "ai"):
            for dimension in (
                "referred",
                f"source/{source}",
                f"entry/{page}",
                "device/mobile" if entry.get("device") == "mobile" else "device/other",
            ):
                report[dimension].update(metrics)
    return {key: dict(values) for key, values in report.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("until", help="Exclusive UTC date, YYYY-MM-DD")
    start, end = window(parser.parse_args().until)
    if end > datetime.now(UTC):
        parser.error("Use a complete UTC window")
    if not umami_db.WEBSITE_ID:
        parser.error("VITE_UMAMI_WEBSITE_ID is required")
    rows = umami_db.fetch(umami_db.SQL_SESSION_EVENTS, start, end)
    print(
        json.dumps(
            {"since": start.isoformat(), "until": end.isoformat(), "counts": summarize(rows)},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
