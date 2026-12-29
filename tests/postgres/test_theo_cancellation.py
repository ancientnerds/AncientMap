# SPDX-License-Identifier: AGPL-3.0-only
"""Theo's DELETE and worker use independent, committed PostgreSQL sessions."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from api.boot_schema import API_BOOT_SCHEMA
from api.routes import auth, theo
from api.services import theo_worker as worker
from api.services.theo_config import DEFERRED_MAX_AGE_HOURS
from api.services.theo_config import THEO_RESEARCH_COST as COST
from pipeline import database
from pipeline.lyra.minimax_limiter import QuotaExhaustedError
from pipeline.lyra.research_state import ResearchState

pytestmark = pytest.mark.integration
REQ = "11111111-2222-3333-4444-555555555555"
OWNER = "test-owner"
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
CORPUS_TABLES = MIGRATIONS / "0014_training_corpus.sql"
CREDIT_HOLD = MIGRATIONS / "0035_research_credit_hold.sql"
# The research fixture replaces it: most tests here look at the row and the credits only.
PERSIST_CORPUS = worker._persist_training_corpus


@pytest.fixture
def research(pg_engine, tmp_path, monkeypatch):
    database.DiscordUser.__table__.create(pg_engine)
    database.CreditGrant.__table__.create(pg_engine)
    database.ResearchRequest.__table__.create(pg_engine)
    # The API adds these columns at boot, outside the ORM declaration.
    with pg_engine.begin() as conn:
        conn.exec_driver_sql(
            "ALTER TABLE research_requests ADD COLUMN started_at timestamp, "
            "ADD COLUMN debug_log jsonb, ADD COLUMN llm_calls integer DEFAULT 0, "
            "ADD COLUMN approved_by varchar(100), ADD COLUMN is_batch boolean NOT NULL DEFAULT false"
        )
        for ddl in API_BOOT_SCHEMA:
            if ddl.label == "constraint discord_users.credits_non_negative":
                conn.exec_driver_sql(ddl.ddl)
        conn.exec_driver_sql(CREDIT_HOLD.read_text(encoding="utf-8"))
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    with database.get_session() as session:
        session.add(
            database.DiscordUser(
                discord_id=OWNER,
                username="Tester",
                credits=3 * COST,
                reserved_credits=2 * COST,
            )
        )
        session.add(
            database.ResearchRequest(
                id=uuid.UUID(REQ),
                user_id=OWNER,
                question="Why?",
                effort="research",
                status="queued",
            )
        )
        session.flush()
        session.execute(text("UPDATE research_requests SET credit_hold=:cost"), {"cost": COST})

    monkeypatch.setattr(theo, "_get_user_id", lambda req: OWNER)
    monkeypatch.setattr(theo, "__file__", str(tmp_path / "api" / "routes" / "theo.py"))
    monkeypatch.setattr(worker, "_live_events", {})
    monkeypatch.setattr(worker, "get_redis_client", lambda: None)
    monkeypatch.setattr(worker, "_plan_time_snapshot", lambda: None)
    monkeypatch.setattr(worker, "_persist_training_corpus", AsyncMock())
    monkeypatch.setattr(worker, "_notify_dossier_ready", Mock())
    monkeypatch.setattr("pipeline.lyra.research_graph.reset_node_for_failed_request", Mock())
    return pg_engine


def _state(engine):
    with engine.connect() as conn:
        return conn.execute(
            text("""
            SELECT status, reservation_released, credits, reserved_credits
            FROM research_requests r JOIN discord_users u ON u.discord_id = r.user_id
            WHERE r.id = :id
        """),
            {"id": REQ},
        ).one()


async def _run(monkeypatch, engine, *, cancel=False, outcome="success", started=None, during=None):
    class Orchestrator:
        async def run(self, *args, **kwargs):
            assert _state(engine).status == "running"
            if started is not None:
                started.append(tuple(_state(engine)))
            if during is not None:
                await during
            if cancel:
                await theo.delete_research(REQ, None)
            if outcome == "quota":
                # The orchestrator flushes the latest progress before raising,
                # so the worker does not receive a context to read it from.
                with engine.begin() as conn:
                    conn.exec_driver_sql(
                        "UPDATE research_requests SET llm_calls = 8, total_tokens = 150, "
                        'sites_found = 27, debug_log = \'[{"msg":"last"}]\''
                    )
                raise QuotaExhaustedError("quota exhausted")
            if outcome == "crash":
                raise RuntimeError("handler unavailable")
            return SimpleNamespace(
                error="" if outcome == "success" else "Handler failed",
                quota_exhausted=outcome == "defer",
                phase="research",
                dossier_summary={"artifact_id": 1},
                debug_log=[],
                total_tokens=12,
                llm_call_count=1,
                registry=SimpleNamespace(sources={}),
                specialist_analyses={},
            )

    monkeypatch.setattr(
        "pipeline.lyra.convergence_orchestrator.ConvergenceOrchestrator", Orchestrator
    )
    visible = []
    append = worker._append_event

    def observe(request_id, item):
        if item["type"] == "done":
            visible.append((item["status"], tuple(_state(engine))))
        append(request_id, item)

    monkeypatch.setattr(worker, "_append_event", observe)
    await worker._process_request(REQ, "Why?")
    return visible


@pytest.mark.parametrize("outcome", ["success", "failure", "defer", "crash", "quota"])
async def test_cancellation_wins_over_the_in_flight_outcome(research, monkeypatch, outcome):
    visible = await _run(monkeypatch, research, cancel=True, outcome=outcome)

    # The other hold on this account belongs to a different request.
    cancelled = ("cancelled", True, 3 * COST, COST)
    assert tuple(_state(research)) == cancelled
    assert visible == [("cancelled", cancelled)]
    worker._notify_dossier_ready.assert_not_called()


async def test_a_run_whose_row_was_deleted_still_saves_what_it_found(research, monkeypatch):
    """Cancel, then Delete, before the run's 30 s cancellation check: its material is in RAM only."""
    with research.begin() as conn:
        conn.exec_driver_sql(CORPUS_TABLES.read_text(encoding="utf-8"))
    monkeypatch.setattr(worker, "_persist_training_corpus", PERSIST_CORPUS)

    class Orchestrator:
        async def run(self, question, emit, **kwargs):
            await theo.delete_research(REQ, None)  # cancels
            await theo.delete_research(REQ, None)  # deletes
            state = ResearchState(question=question, synthesis={"thesis": "Quarried on site"})
            state.registry.register_source(
                "https://example.org/baalbek", "Baalbek", "A quarry report", search_query="quarry"
            )
            state.error = f"Cancelled by user: Research request {REQ} no longer exists"
            return state

    monkeypatch.setattr(
        "pipeline.lyra.convergence_orchestrator.ConvergenceOrchestrator", Orchestrator
    )
    await worker._process_request(REQ, "Why?")

    with research.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM research_requests").scalar_one() == 0
        artifact = conn.exec_driver_sql(
            "SELECT request_id, kind, payload->>'status', payload->'synthesis' "
            "FROM research_artifacts"
        ).one()
        link = conn.exec_driver_sql(
            "SELECT r.request_id, r.search_query, a.full_text FROM theo_source_archive_runs r "
            "JOIN theo_source_archive a USING (source_id)"
        ).one()
    assert tuple(artifact) == (
        REQ,
        "failure_snapshot",
        "cancelled",
        {"thesis": "Quarried on site"},
    )
    assert tuple(link) == (REQ, "quarry", "A quarry report")


@pytest.mark.parametrize(
    "outcome, status", [("success", "researched"), ("defer", "deferred"), ("crash", "failed")]
)
async def test_terminal_event_follows_the_status_and_credit_commit(
    research, monkeypatch, outcome, status
):
    visible = await _run(monkeypatch, research, outcome=outcome)

    final = (status, True, 2 * COST if status == "researched" else 3 * COST, COST)
    assert tuple(_state(research)) == final
    assert visible == [(status, final)]


async def test_rejected_dossier_write_rolls_back_the_charge(research, monkeypatch, caplog):
    # Simulate the final database write failing after research has succeeded.
    with research.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE research_requests ADD CHECK (status <> 'researched')")
    visible = await _run(monkeypatch, research)

    failed = ("failed", True, 3 * COST, COST)
    assert tuple(_state(research)) == failed
    assert visible == [("failed", failed)]
    with research.connect() as conn:
        message = conn.exec_driver_sql("SELECT error_message FROM research_requests").scalar_one()
    # PostgreSQL quotes the refused row and SQLAlchemy the statement's parameters.
    for reported in (message, caplog.text):
        assert "IntegrityError (CheckViolation)" in reported
        assert "Failing row contains" not in reported
        assert "[parameters:" not in reported


@pytest.mark.parametrize("current", ["queued", "running"])
def test_stall_guard_settles_only_its_running_request(research, current):
    with research.begin() as conn:
        conn.execute(text("UPDATE research_requests SET status=:current"), {"current": current})
    worker._mark_failed_running(REQ, "stalled")

    if current == "running":
        assert tuple(_state(research)) == ("failed", True, 3 * COST, COST)
    else:
        assert tuple(_state(research)) == (current, False, 3 * COST, 2 * COST)


def test_stall_guard_cannot_release_a_hold_if_its_write_fails(research):
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET status='running'")
        conn.exec_driver_sql("ALTER TABLE research_requests ADD CHECK (status <> 'failed')")
    worker._mark_failed_running(REQ, "stalled")

    assert tuple(_state(research)) == ("running", False, 3 * COST, 2 * COST)


@pytest.mark.parametrize("current", ["running", "cancelled"])
async def test_a_run_whose_log_the_database_refuses_does_not_stay_running(
    research, monkeypatch, caplog, current
):
    """jsonb takes no NUL character. A source title with one refused the dossier write and the
    failure write alike: the row stayed 'running' with its hold until the worker restarted."""

    class Orchestrator:
        async def run(self, *args, **kwargs):
            if current == "cancelled":
                await theo.delete_research(REQ, None)
            return SimpleNamespace(
                error="",
                dossier_summary={"artifact_id": 1},
                debug_log=[{"msg": "Stele \x00 of Ur"}],
                total_tokens=12,
                llm_call_count=1,
                registry=SimpleNamespace(sources={}),
                specialist_analyses={},
            )

    monkeypatch.setattr(
        "pipeline.lyra.convergence_orchestrator.ConvergenceOrchestrator", Orchestrator
    )
    await worker._supervise(REQ, "Why?", None, False)

    status = "failed" if current == "running" else "cancelled"
    assert tuple(_state(research)) == (status, True, 3 * COST, COST)
    # The dossier write and the failure write were refused. The log says why, not with what.
    assert "UntranslatableCharacter" in caplog.text
    assert "Stele" not in caplog.text


async def test_a_failure_write_is_repeated_until_the_database_takes_it(research, monkeypatch):
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET status='running'")
        conn.exec_driver_sql(
            "ALTER TABLE research_requests ADD CONSTRAINT refuse CHECK (status <> 'failed')"
        )

    async def stalled(*_args):
        raise worker._StallDetected

    async def recovers(_seconds):
        assert tuple(_state(research)) == ("running", False, 3 * COST, 2 * COST)
        with research.begin() as conn:
            conn.exec_driver_sql("ALTER TABLE research_requests DROP CONSTRAINT refuse")

    monkeypatch.setattr(worker, "_run_with_stall_guard", stalled)
    monkeypatch.setattr(worker.asyncio, "sleep", recovers)
    await worker._supervise(REQ, "Why?", None, False)

    assert tuple(_state(research)) == ("failed", True, 3 * COST, COST)


async def test_quota_exception_preserves_the_last_progress(research, monkeypatch):
    await _run(monkeypatch, research, outcome="quota")

    with research.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT status, llm_calls, total_tokens, sites_found, debug_log FROM research_requests"
        ).one()
    assert tuple(row) == ("deferred", 8, 150, 27, [{"msg": "last"}])


@pytest.mark.parametrize("outcome", ["success", "defer"])
async def test_retry_restores_its_hold_before_research(research, monkeypatch, outcome):
    with research.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE research_requests SET status='deferred', reservation_released=TRUE, "
            "completed_at=NOW(), error_message='previous quota error'"
        )
        conn.execute(text("UPDATE discord_users SET reserved_credits=:cost"), {"cost": COST})
    started = []
    await _run(monkeypatch, research, outcome=outcome, started=started)

    assert started == [("running", False, 3 * COST, 2 * COST)]
    if outcome == "success":
        assert tuple(_state(research)) == ("researched", True, 2 * COST, COST)
        with research.connect() as conn:
            assert (
                conn.exec_driver_sql("SELECT error_message FROM research_requests").scalar_one()
                is None
            )
    else:
        assert tuple(_state(research)) == ("deferred", True, 3 * COST, COST)


async def test_retry_cannot_spend_another_requests_hold(research, monkeypatch):
    with research.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE research_requests SET status='deferred', reservation_released=TRUE"
        )
        conn.execute(
            text("UPDATE discord_users SET credits=:cost, reserved_credits=:cost"), {"cost": COST}
        )
    started = []
    visible = await _run(monkeypatch, research, started=started)

    assert started == []
    failed = ("failed", True, COST, COST)
    assert tuple(_state(research)) == failed
    assert visible == [("failed", failed)]
    with research.connect() as conn:
        message = conn.exec_driver_sql("SELECT error_message FROM research_requests").scalar_one()
        assert "Not enough credits" in message


@pytest.mark.parametrize("credits, starts", [(COST, False), (2 * COST, True)])
async def test_only_a_run_that_starts_moves_the_batch_pacing_clock(
    research, monkeypatch, credits, starts
):
    with research.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE research_requests SET status='deferred', reservation_released=TRUE, "
            "started_at=NOW() - INTERVAL '20 hours'"
        )
        conn.execute(
            text("UPDATE discord_users SET credits=:credits, reserved_credits=:cost"),
            {"credits": credits, "cost": COST},
        )

    def last_start():
        with research.connect() as conn:
            return conn.exec_driver_sql("SELECT started_at FROM research_requests").scalar_one()

    before = last_start()
    assert worker._batch_pacing_open()

    started = []
    await _run(monkeypatch, research, started=started)

    assert bool(started) is starts
    assert (last_start() > before) is starts
    assert worker._batch_pacing_open() is not starts


async def test_unlimited_retry_needs_no_balance(research, monkeypatch):
    with research.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE research_requests SET status='deferred', reservation_released=TRUE, "
            "credit_hold=0"
        )
        conn.exec_driver_sql(
            "UPDATE discord_users SET credits=0, reserved_credits=0, is_unlimited=TRUE"
        )
    await _run(monkeypatch, research)

    assert tuple(_state(research)) == ("researched", True, 0, 0)


@pytest.mark.parametrize("concurrent_retry", [False, True])
async def test_cleanup_only_resets_rows_it_actually_expired(
    research, monkeypatch, concurrent_retry
):
    with research.begin() as conn:
        conn.execute(
            text("""
                UPDATE research_requests SET status='deferred', reservation_released=TRUE,
                    completed_at=NOW() - :age * INTERVAL '1 hour'
            """),
            {"age": DEFERRED_MAX_AGE_HOURS + 1},
        )
        conn.execute(text("UPDATE discord_users SET reserved_credits=:cost"), {"cost": COST})
    resets = []
    monkeypatch.setattr("pipeline.lyra.research_graph.reset_node_for_failed_request", resets.append)
    monkeypatch.setattr(worker, "_shutdown", False)

    async def stop(_):
        worker.stop_worker()

    monkeypatch.setattr(worker.asyncio, "sleep", stop)
    if concurrent_retry:

        @event.listens_for(research, "before_cursor_execute")
        def claim_before_expiry(conn, cursor, statement, params, context, many):
            if "status = 'failed'" in statement and "status = 'deferred'" in statement:
                worker._claim_request(REQ)

    await worker.cleanup_stale_deferred()

    if concurrent_retry:
        assert tuple(_state(research)) == ("running", False, 3 * COST, 2 * COST)
        assert resets == []
    else:
        assert tuple(_state(research)) == ("failed", True, 3 * COST, COST)
        assert resets == [REQ]


async def test_history_reflects_the_saved_approval(research, monkeypatch):
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET status='completed', result_json='{}'")
    monkeypatch.setattr(theo, "_require_fresh_researcher", AsyncMock())
    owner = SimpleNamespace(discord_id=OWNER, username="Reviewer")

    approved = await theo.approve_research(REQ, owner)

    assert (await theo.list_research(None))[0]["approved_by"] == approved["approved_by"]


@pytest.fixture
def submission(research, monkeypatch):
    with research.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE research_requests SET status='deferred', reservation_released=TRUE"
        )
        conn.exec_driver_sql("UPDATE discord_users SET reserved_credits=0")
    monkeypatch.setattr(theo, "get_client_ip", lambda req: "local")
    monkeypatch.setattr(theo._theo_limiter, "check", lambda ip: True)
    monkeypatch.setattr("api.cardgame.achievements.check_achievements", Mock())
    owner = SimpleNamespace(discord_id=OWNER, id=1)
    request = theo.ResearchSubmitRequest(question="Who invented the wheel?")
    return request, owner


@pytest.mark.parametrize("balance, unlimited", [(COST, False), (COST - 1, False), (0, True)])
async def test_submit_checks_the_same_available_balance_as_retry(
    research, submission, balance, unlimited
):
    with research.begin() as conn:
        conn.execute(
            text("UPDATE discord_users SET credits=:balance, is_unlimited=:unlimited"),
            {"balance": balance, "unlimited": unlimited},
        )
    request, owner = submission
    if not unlimited and balance < COST:
        with pytest.raises(HTTPException) as exc:
            await theo.submit_research(request, None, owner)
        assert exc.value.status_code == 402
        assert _state(research).reserved_credits == 0
    else:
        assert (await theo.submit_research(request, None, owner)).status == "queued"
        assert _state(research).reserved_credits == (0 if unlimited else COST)


@pytest.mark.parametrize("unlimited", [False, True])
def test_parallel_submissions_share_one_active_slot(research, submission, unlimited):
    request, owner = submission
    with research.begin() as conn:
        conn.execute(text("UPDATE discord_users SET is_unlimited=:flag"), {"flag": unlimited})
    first_thread = threading.get_ident()
    first_count = threading.Event()
    contender_started = threading.Event()
    connections = set()

    @event.listens_for(research, "before_cursor_execute")
    def observe_account_lock(conn, cursor, statement, params, context, many):
        if "discord_users" in statement and "FOR UPDATE" in statement:
            connections.add(conn.connection.driver_connection.get_backend_pid())
            if threading.get_ident() != first_thread:
                # The second session is about to wait on the first one's lock.
                contender_started.set()

    @event.listens_for(research, "after_cursor_execute")
    def overlap_counts(conn, cursor, statement, params, context, many):
        if "COUNT(*)" not in statement or "user_id" not in statement:
            return
        if threading.get_ident() == first_thread:
            first_count.set()
            assert contender_started.wait(timeout=10)
        else:
            # The unprotected query has already counted zero active rows.
            contender_started.set()

    def submit():
        if threading.get_ident() != first_thread:
            assert first_count.wait(timeout=10)
        try:
            return asyncio.run(theo.submit_research(request, None, owner)).status
        except HTTPException as error:
            assert error.status_code == 429
            return "limit"

    with ThreadPoolExecutor(max_workers=1) as pool:
        other = pool.submit(submit)
        results = [submit(), other.result(timeout=10)]
    assert len(connections) == 2
    assert sorted(results) == ["limit", "queued"]
    assert _state(research).reserved_credits == (0 if unlimited else COST)
    with research.connect() as conn:
        assert (
            conn.exec_driver_sql(
                "SELECT count(*) FROM research_requests WHERE status='queued'"
            ).scalar_one()
            == 1
        )


async def test_delete_owns_the_row_from_status_read_to_cancellation(research):
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET status='running'")
    blocked = []

    @event.listens_for(research, "after_cursor_execute")
    def competing_worker(conn, cursor, statement, params, context, many):
        if "SELECT user_id, status, is_public FROM research_requests" not in statement:
            return
        try:
            with research.begin() as contender:
                contender.execute(
                    text("SELECT id FROM research_requests WHERE id = :id FOR UPDATE NOWAIT"),
                    {"id": REQ},
                )
        except OperationalError as error:
            assert error.orig.pgcode == "55P03"  # lock_not_available
            blocked.append(True)

    await theo.delete_research(REQ, None)

    assert blocked == [True]
    assert tuple(_state(research)) == ("cancelled", True, 3 * COST, COST)


@pytest.fixture
def submit(research, submission):
    """Submit through the route, so the run starts exactly as the account then stands.

    One hold on the account belongs to another request. Nothing here may touch it.
    """
    request, owner = submission

    async def start(*, unlimited):
        with research.begin() as conn:
            conn.exec_driver_sql("DELETE FROM research_requests")
            conn.execute(
                text(
                    "UPDATE discord_users SET credits=:credits, reserved_credits=:other, "
                    "is_unlimited=:unlimited"
                ),
                {"credits": 3 * COST, "other": COST, "unlimited": unlimited},
            )
        await theo.submit_research(request, None, owner)
        with research.begin() as conn:
            conn.execute(text("UPDATE research_requests SET id=:id"), {"id": REQ})
        assert _state(research).reserved_credits == (COST if unlimited else 2 * COST)

    return start


async def _founder(action, amount):
    """The founder's own endpoint, on the test account."""
    with database.get_session() as session:
        user_id = str(session.query(database.DiscordUser).one().id)
    body = auth.CreditAdjustRequest(user_id=user_id, action=action, amount=amount)
    return await auth.admin_adjust_credits(body, None)


@pytest.mark.parametrize("changed", ["queued", "running"])
@pytest.mark.parametrize("outcome", ["success", "defer", "crash", "cancel"])
@pytest.mark.parametrize("unlimited", [False, True], ids=["started-limited", "started-unlimited"])
async def test_the_start_of_a_run_decides_who_pays_for_it(
    research, submit, monkeypatch, unlimited, outcome, changed
):
    await submit(unlimited=unlimited)
    flip = _founder("set_unlimited", 0 if unlimited else 1)
    if changed == "queued":
        await flip
    await _run(
        monkeypatch,
        research,
        during=flip if changed == "running" else None,
        cancel=outcome == "cancel",
        outcome="success" if outcome == "cancel" else outcome,
    )

    state = _state(research)
    assert state.reservation_released
    paid = COST if outcome == "success" and not unlimited else 0
    assert (state.credits, state.reserved_credits) == (3 * COST - paid, COST)


@pytest.mark.parametrize("unlimited", [False, True], ids=["started-limited", "started-unlimited"])
async def test_a_deferred_run_goes_on_as_it_started(research, submit, monkeypatch, unlimited):
    await submit(unlimited=unlimited)
    await _run(monkeypatch, research, outcome="quota")
    assert tuple(_state(research)) == ("deferred", True, 3 * COST, COST)
    await _founder("set_unlimited", 0 if unlimited else 1)
    if unlimited:
        await _founder("set", 0)  # a run that never held credits needs none for its retry

    started = []
    await _run(monkeypatch, research, started=started)

    balance = 0 if unlimited else 3 * COST
    held = COST if unlimited else 2 * COST
    assert started == [("running", False, balance, held)]
    assert tuple(_state(research)) == ("researched", True, 0 if unlimited else 2 * COST, COST)


@pytest.mark.parametrize("unlimited", [False, True], ids=["started-limited", "started-unlimited"])
async def test_the_next_run_uses_the_new_state(
    research, submission, submit, monkeypatch, unlimited
):
    await submit(unlimited=unlimited)
    await _run(monkeypatch, research, during=_founder("set_unlimited", 0 if unlimited else 1))
    before = _state(research)

    request, owner = submission
    await theo.submit_research(request, None, owner)

    held = _state(research).reserved_credits - before.reserved_credits
    assert held == (COST if unlimited else 0)


@pytest.mark.parametrize(
    "action, amount, balance",
    [
        ("add", 50, 3 * COST + 50),
        ("remove", 50, 3 * COST - 50),
        ("set", 5 * COST, 5 * COST),
        ("set", COST, COST),
        # Less than the run holds: it takes what is left. The balance cannot go below zero.
        ("set", COST - 1, COST - 1),
        ("remove", 9 * COST, 0),
    ],
)
@pytest.mark.parametrize("outcome", ["success", "failure"])
async def test_a_founder_balance_change_leaves_the_hold_alone(
    research, submit, monkeypatch, action, amount, balance, outcome
):
    await submit(unlimited=False)
    seen = []

    async def adjust():
        await _founder(action, amount)
        seen.append(tuple(_state(research)))

    await _run(monkeypatch, research, during=adjust(), outcome=outcome)

    assert seen == [("running", False, balance, 2 * COST)]
    if outcome == "success":
        assert tuple(_state(research)) == ("researched", True, max(0, balance - COST), COST)
    else:
        assert tuple(_state(research)) == ("failed", True, balance, COST)


def _wait_for_a_blocked_session(engine):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with engine.connect() as conn:
            if conn.exec_driver_sql(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
            ).scalar_one():
                return
        time.sleep(0.02)
    raise AssertionError("no session waits for the account")


@pytest.mark.parametrize("first", ["founder", "settlement"])
@pytest.mark.parametrize("action, amount", [("add", 50), ("set_unlimited", 1)])
async def test_a_founder_change_and_a_settlement_take_turns(
    research, submit, first, action, amount
):
    """Whoever locks the account first commits. The other one waits and counts from there."""
    await submit(unlimited=False)
    with research.begin() as conn:
        conn.exec_driver_sql("UPDATE research_requests SET status='running'")
    waiting = []

    def change():
        asyncio.run(_founder(action, amount))

    def settle():
        with database.get_session() as session:
            written = session.execute(
                text("UPDATE research_requests SET status='researched' WHERE status='running'")
            )
            worker._commit_outcome(session, REQ, written, "researched")

    winner, other = (change, settle) if first == "founder" else (settle, change)

    with ThreadPoolExecutor(max_workers=2) as pool:

        @event.listens_for(research, "after_cursor_execute")
        def let_the_other_one_in(conn, cursor, statement, params, context, many):
            owns_account = "discord_users" in statement and (
                "FOR UPDATE" in statement or "UPDATE discord_users" in statement
            )
            if owns_account and not waiting:
                waiting.append(pool.submit(other))
                _wait_for_a_blocked_session(research)

        pool.submit(winner).result(timeout=20)
        waiting[0].result(timeout=20)

    added = 50 if action == "add" else 0
    assert tuple(_state(research)) == ("researched", True, 2 * COST + added, COST)


async def test_a_topic_the_feeder_queued_is_never_charged(research, monkeypatch):
    """The feeder and the bulk script insert rows without a hold, whatever the account is."""
    with research.begin() as conn:
        conn.exec_driver_sql("DELETE FROM research_requests")
        conn.execute(
            text(
                "INSERT INTO research_requests (id, user_id, question, effort, status, is_batch) "
                "VALUES (:id, :uid, 'Why?', 'high', 'queued', TRUE)"
            ),
            {"id": REQ, "uid": OWNER},
        )
    await _run(monkeypatch, research)

    assert tuple(_state(research)) == ("researched", True, 3 * COST, 2 * COST)
