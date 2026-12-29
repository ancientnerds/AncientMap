#!/usr/bin/env python3
"""Report Theo's API token counts and the weekly window's remaining time.

MiniMax's `weekly_remains_time` is a countdown in milliseconds. Neither
the countdown nor the reported token count measures weekly quota usage.

Usage (on the VPS):
    docker exec ancient_nerds_api python scripts/theo_plan_cost.py
    docker exec ancient_nerds_api python scripts/theo_plan_cost.py --limit 20
"""

from __future__ import annotations

import argparse

from sqlalchemy import text

from pipeline.database import get_session


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10, help="how many recent runs")
    args = parser.parse_args()

    with get_session() as session:
        rows = session.execute(
            text("""
                SELECT left(question, 44) AS q,
                       total_tokens,
                       plan_weekly_remains_start AS s,
                       plan_weekly_remains_end   AS e,
                       ROUND(duration_ms / 3600000.0, 1) AS hours,
                       completed_at::date AS day
                FROM research_requests
                WHERE plan_weekly_remains_start IS NOT NULL
                  AND plan_weekly_remains_end IS NOT NULL
                ORDER BY completed_at DESC NULLS LAST
                LIMIT :lim
            """),
            {"lim": args.limit},
        ).fetchall()

    if not rows:
        print("No runs with both weekly time readings.")
        return

    print("MiniMax weekly time left at each probe. Quota usage is unknown.")
    print(
        f"{'day':<11} {'h':>5} {'reported tokens':>15} {'start (ms)':>12} {'end (ms)':>12}  question"
    )
    for r in rows:
        day = str(r.day) if r.day is not None else "—"
        hours = r.hours if r.hours is not None else "—"
        reported = r.total_tokens if r.total_tokens is not None else "—"
        print(f"{day:<11} {hours:>5} {reported:>15} {r.s:>12} {r.e:>12}  {r.q}")


if __name__ == "__main__":
    main()
