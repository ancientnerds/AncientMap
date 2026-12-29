# SPDX-License-Identifier: AGPL-3.0-only
"""A missing quota or pacing measurement must not be reported as a good one."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from api.services import theo_config as config
from api.services import theo_quota_monitor as monitor
from api.services import theo_worker as worker
from tests.fake_sql import RecordingSession


@pytest.mark.parametrize(
    ("failed_query", "can_start"),
    [("MAX(started_at)", False), ("AVG(duration_ms)", False), (None, True)],
)
async def test_batch_reads_distinguish_no_history_from_a_failed_query(
    monkeypatch, failed_query, can_start
):
    """The UI lane must remain claimable even if batch pacing cannot be established."""

    class PacingSession(RecordingSession):
        def execute(self, stmt, params=None):
            if failed_query and failed_query in str(stmt):
                raise OperationalError("read", {}, RuntimeError("unavailable"))
            return super().execute(stmt, params)

    session = PacingSession({"MAX(started_at)": [(None,)], "AVG(duration_ms)": [(None,)]})

    async def end_poll(_delay):
        worker.stop_worker()

    monkeypatch.setattr(worker, "asyncio", SimpleNamespace(sleep=end_poll))
    monkeypatch.setattr(worker, "_shutdown", False)
    monkeypatch.setattr(worker, "_active_runs", {})
    monkeypatch.setattr(worker, "_avg_run_cache", None)
    monkeypatch.setattr(worker, "_touch_worker_heartbeat", lambda: None)
    monkeypatch.setattr(worker, "get_session", lambda: session)
    monkeypatch.setattr(config, "THEO_BATCH_MAX_DAYS_TO_RESET", 7)
    monkeypatch.setattr(
        monitor,
        "get_watchdog_state",
        lambda: {"tier": monitor.TIER_HEALTHY, "weekly_remaining_percent": 100},
    )

    await worker._poll_loop()

    (claim,) = [params for sql, params in session.log if "SELECT id::text" in sql]
    assert claim["batch_claimable"] is can_start
    assert config.DEFERRED_RETRY_BACKOFF_S in claim.values()
    if failed_query:
        assert worker._avg_run_cache is None


def test_window_clock_is_never_reported_as_tokens(monkeypatch, caplog):
    session = RecordingSession()
    monkeypatch.setattr(worker, "get_session", lambda: session)
    monkeypatch.setattr(
        "pipeline.lyra.minimax_shared.probe_minimax_quota",
        lambda *, force: {"ok": True, "weekly_remains_ms": 3_600_000, "weekly_start_time": 100},
    )
    caplog.set_level(logging.INFO, logger=worker.__name__)

    worker._record_plan_time("paper", (7_200_000, 100))

    (params,) = [p for sql, p in session.log if "plan_weekly_remains_end" in sql]
    assert 3_600_000 in params.values()
    assert "tokens" not in caplog.text
    assert "ms" in caplog.text


def test_exhausted_week_still_blocks_without_a_five_hour_reading():
    assert monitor._classify_tier(None, weekly_remaining_percent=0) == monitor.TIER_EXHAUSTED


@pytest.mark.parametrize("raises", [False, True])
async def test_failed_probe_cannot_keep_a_stale_success_alive(monkeypatch, raises):
    async def end_probe(_delay):
        raise asyncio.CancelledError

    def probe():
        if raises:
            raise RuntimeError("probe unavailable")
        return {
            "ok": True,
            "five_hour_remaining_percent": "unknown",
            "weekly_remaining_percent": 90,
        }

    state = {
        **monitor._state,
        "tier": monitor.TIER_HEALTHY,
        "last_probe_ok": True,
        "last_probe_at": "previous",
        "probe_count": 17,
        "consecutive_failures": monitor._PROBE_FAILURE_DEMOTE_THRESHOLD - 1,
    }
    monkeypatch.setattr(monitor, "_state", state)
    monkeypatch.setattr(
        monitor, "asyncio", SimpleNamespace(sleep=end_probe, to_thread=asyncio.to_thread)
    )
    monkeypatch.setattr(monitor, "_publish_state", lambda: None)
    monkeypatch.setattr(monitor, "_notify_transition", lambda *args: None)
    monkeypatch.setattr("pipeline.lyra.minimax_shared.probe_minimax_quota", probe)

    with pytest.raises(asyncio.CancelledError):
        await monitor._loop()

    assert state["last_probe_ok"] is False
    assert state["last_probe_at"] != "previous"
    assert state["probe_count"] == 18
    assert state["consecutive_failures"] == monitor._PROBE_FAILURE_DEMOTE_THRESHOLD
    assert state["tier"] == monitor.TIER_UNKNOWN
