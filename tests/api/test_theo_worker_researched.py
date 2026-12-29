"""The worker's research-only branch (spec 2.4): researched, dossier summary, no auto-publish."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import DataError

from api.services import theo_worker as tw
from tests.fake_sql import RecordingSession

REQ = "11111111-2222-3333-4444-555555555555"
# The statement that reads a claimable row and locks it, and its answer.
CLAIMABLE = "status IN ('queued', 'deferred')"
CLAIM = SimpleNamespace(user_id="owner", reservation_released=False)
SUMMARY = {
    "artifact_id": 8812,
    "version": 1,
    "created_at": "2026-09-28T09:14:03+00:00",
    "counts": {
        "angles": 7,
        "findings": 2937,
        "sources": 3697,
        "final_claims": 38,
        "revised_claims": 5,
        "speculative_claims": 9,
        "images": 150,
    },
    "archive": {
        "cited_sources": 171,
        "full_text": 150,
        "abstract_only": 12,
        "missing": 6,
        "tdm_reserved": 3,
    },
}


def _run(monkeypatch, session: RecordingSession, *, error: str = "") -> dict[str, list]:
    calls: dict[str, list] = {
        "credits": [],
        "corpus": [],
        "explored": [],
        "thinking": [],
        "webhook": [],
    }
    ctx = SimpleNamespace(
        error=error,
        quota_exhausted=False,
        phase="synthesizing",
        synthesis={"thesis": "Quarried on site"},
        dossier_summary=SUMMARY,
        debug_log=[{"msg": "x"}],
        total_tokens=1234,
        llm_call_count=56,
        registry=SimpleNamespace(sources={"a1b2c3d4e5f6": object()}),
        specialist_analyses={"geo": []},
    )

    class FakeOrchestrator:
        async def run(self, question, emit, **kwargs):
            return ctx

    async def fake_corpus(ctx_, request_id, artifact):
        calls["corpus"].append((request_id, artifact))

    monkeypatch.setattr(tw, "get_session", lambda: session)
    monkeypatch.setattr(tw, "get_redis_client", lambda: None)
    monkeypatch.setattr(tw, "_plan_time_snapshot", lambda: None)
    monkeypatch.setattr(tw, "_record_plan_time", lambda request_id, start: None)
    monkeypatch.setattr(
        tw, "_deduct_credits", lambda session, request_id: calls["credits"].append(request_id)
    )
    monkeypatch.setattr(tw, "_persist_training_corpus", fake_corpus)
    monkeypatch.setattr(tw, "_live_events", {})
    monkeypatch.setattr(
        "pipeline.lyra.convergence_orchestrator.ConvergenceOrchestrator", FakeOrchestrator
    )
    monkeypatch.setattr(
        "pipeline.lyra.research_graph.mark_node_explored",
        lambda request_id: calls["explored"].append(request_id),
    )
    monkeypatch.setattr(
        "pipeline.lyra.thinking_log.log_thinking",
        lambda kind, summary, details=None: calls["thinking"].append((kind, summary, details)),
    )
    monkeypatch.setattr(
        "api.services.notify.send_discord_webhook",
        lambda payload: calls["webhook"].append(payload) or False,
    )
    return calls


async def test_success_ends_researched_with_the_dossier_and_no_publish(monkeypatch):
    session = RecordingSession({CLAIMABLE: [CLAIM], "SET status = 'researched'": [object()]})
    calls = _run(monkeypatch, session)

    await tw._process_request(REQ, "Who cut the Baalbek monoliths?", None, is_batch=True)

    update = session.statement_with("SET status = 'researched'")
    params = next(p for sql, p in session.log if sql == update)
    assert json.loads(params["result"]) == {"dossier": SUMMARY, "title": None}
    assert "status = 'running'" in update
    assert not [sql for sql in session.statements() if "is_public = TRUE" in sql]
    assert calls["credits"] == [REQ]
    assert calls["corpus"] == [(REQ, None)]
    assert calls["explored"] == [REQ]
    kind, _summary, details = calls["thinking"][0]
    assert kind == "run_event"
    assert details["event"] == "dossier_ready"
    assert len(calls["webhook"]) == 1
    assert tw._live_events[REQ][-1] == {"type": "done", "status": "researched"}


async def test_a_ui_run_is_researched_too_but_touches_no_graph_node(monkeypatch):
    session = RecordingSession({CLAIMABLE: [CLAIM], "SET status = 'researched'": [object()]})
    calls = _run(monkeypatch, session)

    await tw._process_request(REQ, "A website question", None, is_batch=False)

    assert session.statement_with("SET status = 'researched'")
    assert calls["explored"] == []
    assert calls["thinking"] == []
    assert len(calls["webhook"]) == 1


async def test_a_run_cancelled_mid_flight_is_not_announced(monkeypatch):
    # The researched UPDATE is guarded on status='running'; a DELETE flipped the row.
    session = RecordingSession(
        {
            CLAIMABLE: [CLAIM],
            "SELECT status FROM research_requests": [("cancelled",)],
        }
    )
    calls = _run(monkeypatch, session)
    monkeypatch.setattr(
        "pipeline.lyra.research_graph.reset_node_for_failed_request", lambda rid: None
    )

    await tw._process_request(REQ, "q", None, is_batch=True)

    assert calls["explored"] == []
    assert calls["webhook"] == []
    assert calls["credits"] == []
    assert tw._live_events[REQ] == [{"type": "done", "status": "cancelled"}]


@pytest.mark.parametrize(
    "row, announced",
    [
        ([], ["cancelled"]),  # cancelled, then deleted
        ([("cancelled",)], ["cancelled"]),
        ([("queued",)], []),  # a restarted worker owns the row now
    ],
)
async def test_a_stopped_run_keeps_its_material_whatever_became_of_its_row(
    monkeypatch, row, announced
):
    session = RecordingSession({CLAIMABLE: [CLAIM], "SELECT status FROM research_requests": row})
    calls = _run(monkeypatch, session, error="Cancelled by user: the row is no longer 'running'")
    resets: list[str] = []
    monkeypatch.setattr("pipeline.lyra.research_graph.reset_node_for_failed_request", resets.append)

    await tw._process_request(REQ, "q", None, is_batch=True)

    ((request_id, (kind, snapshot)),) = calls["corpus"]
    assert (request_id, kind, snapshot["status"]) == (REQ, "failure_snapshot", "cancelled")
    assert snapshot["synthesis"] == {"thesis": "Quarried on site"}
    assert [event["status"] for event in tw._live_events[REQ]] == announced
    # A node left 'researching' by a dead run can never be researched again.
    assert resets == [REQ] * len(announced)


QUOTED = "DETAIL: a private finding"


class RefusingSession(RecordingSession):
    """Refuses the write that contains `refused`. Driver and SQLAlchemy quote what it carried."""

    def __init__(self, refused: str, answers: dict[str, list]) -> None:
        super().__init__(answers)
        self.refused = refused

    def execute(self, stmt, params=None):
        result = super().execute(stmt, params)
        if self.refused in str(stmt):
            raise DataError(str(stmt), params, ValueError(QUOTED))
        return result


@pytest.mark.parametrize("error", ["", "Handler failed"])
async def test_a_refused_outcome_write_is_reported_without_its_parameters(
    monkeypatch, caplog, error
):
    # The failure write carries the run's log, so the database can refuse both writes alike.
    refused = "debug_log = COALESCE" if error else "SET status = 'researched'"
    session = RefusingSession(refused, {CLAIMABLE: [CLAIM], "error_message = :msg": [object()]})
    _run(monkeypatch, session, error=error)
    monkeypatch.setattr(
        "pipeline.lyra.research_graph.reset_node_for_failed_request", lambda rid: None
    )

    await tw._supervise(REQ, "q", None, False)

    messages = [params["msg"] for sql, params in session.log if "error_message = :msg" in sql]
    assert "DataError" in messages[-1]
    assert "DataError (ValueError)" in caplog.text
    for reported in (*messages, caplog.text):
        assert QUOTED not in reported
        assert "[parameters:" not in reported


async def test_a_refused_corpus_write_is_logged_without_the_findings(monkeypatch, caplog):
    def refuse(_request_id, _kind, payload, _ref):
        raise DataError("INSERT INTO research_artifacts", payload, ValueError(QUOTED))

    monkeypatch.setattr("pipeline.lyra.training_corpus.save_artifact", refuse)

    await tw._persist_training_corpus(None, REQ, ("failure_snapshot", {"claim": "a private claim"}))

    assert "DataError (ValueError)" in caplog.text
    assert "private" not in caplog.text


async def test_a_retry_with_no_available_credits_never_starts_research(monkeypatch):
    session = RecordingSession(
        {
            CLAIMABLE: [SimpleNamespace(user_id="owner", reservation_released=True)],
            "SET credit_hold": [(tw.THEO_RESEARCH_COST,)],
            "FROM discord_users": [SimpleNamespace(available=0, is_unlimited=False)],
            "SET status = 'researched'": [object()],
        }
    )
    calls = _run(monkeypatch, session)
    monkeypatch.setattr(
        "pipeline.lyra.research_graph.reset_node_for_failed_request", lambda rid: None
    )

    await tw._process_request(REQ, "q")

    assert calls["credits"] == []
    assert calls["corpus"] == []
    assert tw._live_events[REQ] == [{"type": "done", "status": "failed"}]
    assert any("Not enough credits" in str(params) for _, params in session.log)


async def test_cleanup_resets_only_the_expired_request(monkeypatch):
    session = RecordingSession({"RETURNING id::text": [SimpleNamespace(id=REQ)]})
    resets = []
    monkeypatch.setattr(tw, "get_session", lambda: session)
    monkeypatch.setattr(tw, "_shutdown", False)
    monkeypatch.setattr("pipeline.lyra.research_graph.reset_node_for_failed_request", resets.append)

    async def stop(_):
        tw.stop_worker()

    monkeypatch.setattr(tw.asyncio, "sleep", stop)
    await tw.cleanup_stale_deferred()

    assert resets == [REQ]
    assert "WHERE status = 'deferred'" in session.statement_with("RETURNING id::text")
    assert session.statement_with("SET reservation_released = TRUE")
    assert session.commits == 1


def test_stale_stall_guard_does_not_release_or_reset_a_queued_run(monkeypatch):
    session = RecordingSession({"SELECT status FROM research_requests": [("queued",)]})
    resets = []
    monkeypatch.setattr(tw, "get_session", lambda: session)
    monkeypatch.setattr("pipeline.lyra.research_graph.reset_node_for_failed_request", resets.append)

    tw._mark_failed_running(REQ, "stalled")

    assert resets == []
    assert not any("reservation_released" in sql for sql in session.statements())


@pytest.mark.parametrize("breaks", ["webhook", "explored", "corpus"])
async def test_a_failing_close_out_never_turns_a_researched_run_into_a_failure(monkeypatch, breaks):
    """The dossier and the researched status are committed: a failure in what follows (the
    corpus snippets, the graph node, the owner notice) is raised loudly, but it must not
    rewrite the row to 'failed' or hand the node back to the frontier."""
    session = RecordingSession({CLAIMABLE: [CLAIM], "SET status = 'researched'": [object()]})
    calls = _run(monkeypatch, session)
    resets: list[str] = []
    monkeypatch.setattr("pipeline.lyra.research_graph.reset_node_for_failed_request", resets.append)

    def broken(*_args, **_kwargs):
        raise RuntimeError(f"{breaks} is down")

    async def broken_corpus(*_args, **_kwargs):
        broken()

    target = {
        "webhook": ("api.services.notify.send_discord_webhook", broken),
        "explored": ("pipeline.lyra.research_graph.mark_node_explored", broken),
        "corpus": (tw, "_persist_training_corpus", broken_corpus),
    }[breaks]
    monkeypatch.setattr(*target)

    with pytest.raises(RuntimeError, match=f"{breaks} is down"):
        await tw._process_request(REQ, "Who cut the Baalbek monoliths?", None, is_batch=True)

    assert not [sql for sql in session.statements() if "error_message = :msg" in sql]
    assert resets == []
    assert calls["credits"] == [REQ]
    assert tw._live_events[REQ][-1] == {"type": "done", "status": "researched"}


@pytest.mark.parametrize("refusals", [0, 2, 99])
async def test_a_run_without_a_saved_outcome_is_marked_failed_with_bounded_retries(
    monkeypatch, caplog, refusals
):
    """The database refused the run's own final write, so the row still says 'running'."""
    messages: list[str] = []
    waits: list[float] = []

    async def crashed(*_args):
        raise RuntimeError("the private row the database quotes")

    def mark(request_id, message):
        assert request_id in tw._active_runs  # the slot stays taken until the row is settled
        messages.append(message)
        return len(messages) > refusals

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(tw, "_run_with_stall_guard", crashed)
    monkeypatch.setattr(tw, "_mark_failed_running", mark)
    monkeypatch.setattr(tw.asyncio, "sleep", sleep)
    monkeypatch.setattr(tw, "_active_runs", {REQ: (None, False)})

    await tw._supervise(REQ, "q", None, False)

    assert len(messages) == min(refusals, len(waits)) + 1
    assert "RuntimeError" in messages[0]
    assert "private row" not in messages[0]
    assert waits == sorted(waits)
    assert sum(waits) < 600
    unsettled = [r for r in caplog.records if "stays 'running'" in r.getMessage()]
    assert len(unsettled) == (refusals == 99)
    assert tw._active_runs == {}


def test_the_auto_publish_path_is_gone():
    assert not hasattr(tw, "_auto_publish")
    assert not hasattr(tw, "_paper_artifact")


# --- pacing and feeder (spec 2.4) ---------------------------------------------


def test_run_pacing_constants():
    from api.services import theo_config

    assert theo_config.THEO_RUN_COST_PCT == 9.0
    assert theo_config.THEO_RUN_EST_HOURS == 11.0
    assert theo_config.THEO_MAX_UNWRITTEN_DOSSIERS == 6
    assert not hasattr(theo_config, "THEO_PAPER_COST_PCT")
    assert not hasattr(theo_config, "THEO_PAPER_EST_HOURS")


def test_average_run_hours_come_from_research_only_rows(monkeypatch):
    session = RecordingSession({"AVG(duration_ms)": [(36_000_000,)]})
    monkeypatch.setattr(tw, "get_session", lambda: session)
    monkeypatch.setattr(tw, "_avg_run_cache", None)
    assert tw._avg_batch_run_hours() == 10.0
    sql = session.statements()[0]
    assert "status IN ('completed', 'researched')" in sql
    assert "result_json::jsonb -> 'dossier' IS NOT NULL" in sql


def test_average_run_hours_fall_back_to_the_estimate_without_history(monkeypatch):
    monkeypatch.setattr(tw, "get_session", lambda: RecordingSession({}))
    monkeypatch.setattr(tw, "_avg_run_cache", None)
    assert tw._avg_batch_run_hours() == 11.0


def test_feeder_backlog_counts_pending_batch_rows_and_unwritten_dossiers(monkeypatch):
    session = RecordingSession(
        {"FROM research_requests": [SimpleNamespace(pending=0, unwritten=6)]}
    )
    monkeypatch.setattr(tw, "get_session", lambda: session)
    assert tw._read_feeder_backlog() == (0, 6)
    sql = session.statements()[0]
    assert "status = 'researched'" in sql
    assert "status IN ('queued', 'running', 'deferred')" in sql


@pytest.mark.parametrize(
    ("pending", "unwritten", "expected"),
    [(0, 0, True), (0, 5, True), (0, 6, False), (1, 0, False)],
)
def test_the_feeder_enqueues_only_into_an_empty_queue_below_the_cap(pending, unwritten, expected):
    assert tw._feeder_may_enqueue(pending, unwritten, 6) is expected
