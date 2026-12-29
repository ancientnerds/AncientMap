# SPDX-License-Identifier: AGPL-3.0-only
"""The weekly quota clocks on a run's row are optional measurements.

Losing one must be visible in the log and must not decide what happens to the run.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.exc import OperationalError

from api.services import theo_worker as tw
from tests.fake_sql import RecordingSession

REQ = "11111111-2222-3333-4444-555555555555"


class ClockSession(RecordingSession):
    """Refuses the UPDATE of one clock column, as a lost connection would."""

    def __init__(self, lost_write: str) -> None:
        super().__init__(
            {
                "status IN ('queued', 'deferred')": [
                    SimpleNamespace(user_id="owner", reservation_released=False)
                ],
                "SET status = 'researched'": [object()],
            }
        )
        self.lost_write = lost_write

    def execute(self, stmt, params=None):
        result = super().execute(stmt, params)
        if self.lost_write in str(stmt):
            raise OperationalError(str(stmt), {}, Exception("private row contents"))
        return result


@pytest.mark.parametrize("column", ["plan_weekly_remains_start", "plan_weekly_remains_end"])
async def test_a_lost_clock_write_does_not_decide_the_run(monkeypatch, caplog, column):
    write = f"SET {column} = :bal"
    session = ClockSession(write)
    charged: list[str] = []
    runs: list[str] = []

    class Orchestrator:
        async def run(self, question, emit, **kwargs):
            runs.append(kwargs["request_id"])
            return SimpleNamespace(
                error="",
                dossier_summary={"artifact_id": 1},
                debug_log=[],
                total_tokens=12,
                llm_call_count=1,
                registry=SimpleNamespace(sources={}),
                specialist_analyses={},
            )

    monkeypatch.setattr(tw, "get_session", lambda: session)
    monkeypatch.setattr(tw, "get_redis_client", lambda: None)
    monkeypatch.setattr(tw, "_live_events", {})
    monkeypatch.setattr(tw, "_plan_time_snapshot", lambda: (7_200_000, 100))
    monkeypatch.setattr(tw, "_deduct_credits", lambda _session, rid: charged.append(rid))
    monkeypatch.setattr(tw, "_persist_training_corpus", AsyncMock())
    monkeypatch.setattr(tw, "_notify_dossier_ready", Mock())
    monkeypatch.setattr(
        "pipeline.lyra.convergence_orchestrator.ConvergenceOrchestrator", Orchestrator
    )

    with caplog.at_level(logging.ERROR, logger=tw.logger.name):
        await tw._process_request(REQ, "Who cut the Baalbek monoliths?")

    # The write was attempted and refused, and the run went on to its own end.
    assert session.statement_with(write)
    assert runs == [REQ]
    assert session.statement_with("SET status = 'researched'")
    assert not any("error_message = :msg" in sql for sql in session.statements())
    assert charged == [REQ]
    assert tw._live_events[REQ] == [{"type": "done", "status": "researched"}]
    # One log line names the run and the error type, never the row a statement error can quote.
    (record,) = caplog.records
    assert REQ in record.getMessage()
    assert "OperationalError" in record.getMessage()
    assert "private row contents" not in record.getMessage()
