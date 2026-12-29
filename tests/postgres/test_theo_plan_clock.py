# SPDX-License-Identifier: AGPL-3.0-only
"""A refused quota-clock write leaves the run's own transactions, and its charge, untouched."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from api.services import theo_worker as worker
from tests.postgres.test_theo_cancellation import COST, REQ, _run, _state
from tests.postgres.test_theo_cancellation import research as research

pytestmark = pytest.mark.integration

START, END, WEEK = 7_200_000, 3_600_000, 1_767_225_600_000


@pytest.fixture
def clocks(monkeypatch):
    """Two readings of the plan clock: one at the claim, one after the research."""
    readings = iter([(START, WEEK), (END, WEEK)])
    monkeypatch.setattr(worker, "_plan_time_snapshot", lambda: next(readings))


def _clocks(engine):
    with engine.connect() as conn:
        return tuple(
            conn.execute(
                text(
                    "SELECT plan_weekly_remains_start, plan_week_start_ms, "
                    "plan_weekly_remains_end FROM research_requests WHERE id = :id"
                ),
                {"id": REQ},
            ).one()
        )


@pytest.mark.parametrize(
    "refused, kept",
    [
        (None, (START, WEEK, END)),
        ("plan_weekly_remains_start", (None, None, END)),
        ("plan_weekly_remains_end", (START, WEEK, None)),
    ],
)
@pytest.mark.parametrize("outcome, status", [("success", "researched"), ("defer", "deferred")])
async def test_the_outcome_and_the_charge_do_not_depend_on_a_clock(
    research, clocks, monkeypatch, refused, kept, outcome, status
):
    if refused:
        with research.begin() as conn:
            conn.exec_driver_sql(f"ALTER TABLE research_requests ADD CHECK ({refused} IS NULL)")
    visible = await _run(monkeypatch, research, outcome=outcome)

    # The hold is settled once, and only a researched run is charged. The account's other hold
    # belongs to a different request.
    final = (status, True, 2 * COST if status == "researched" else 3 * COST, COST)
    assert tuple(_state(research)) == final
    assert visible == [(status, final)]
    assert _clocks(research) == kept


async def test_a_retry_does_not_keep_the_clocks_of_the_abandoned_attempt(research, monkeypatch):
    with research.begin() as conn:
        conn.execute(
            text(
                "UPDATE research_requests SET status = 'deferred', plan_weekly_remains_start = :s, "
                "plan_week_start_ms = :w, plan_weekly_remains_end = :e"
            ),
            {"s": START, "w": WEEK, "e": END},
        )
    # The retry starts while the quota probe is unavailable and has it back at its end.
    readings = iter([None, (END - 1, WEEK)])
    monkeypatch.setattr(worker, "_plan_time_snapshot", lambda: next(readings))

    await _run(monkeypatch, research)

    assert _state(research).status == "researched"
    assert _clocks(research) == (None, None, END - 1)
