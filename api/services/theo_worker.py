"""
Background worker for Theodore Furcade — processes research requests asynchronously.

Polls the research_requests table for queued requests (FIFO), runs the
research-only convergence pipeline and marks a finished run 'researched': its
dossier waits in research_artifacts for the Claude write (spec 2.4).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import TextClause, text
from sqlalchemy.exc import SQLAlchemyError

from api.cache import get_redis_client, mark_redis_lost
from api.services import theo_quota_monitor
from api.services.theo_config import (
    DEFERRED_RETRY_BACKOFF_S,
    QUOTA_PROBE_INTERVAL_S,
    THEO_MAX_UNWRITTEN_DOSSIERS,
    THEO_MIN_TASK_INTERVAL_S,
    THEO_PARALLEL_SLOTS,
    THEO_RESEARCH_COST,
)
from pipeline.database import affected_rows, get_session

# One spelling of the weekly reset, shared with the phase-3 search stage's quota gate.
from pipeline.lyra.minimax_shared import hours_until_weekly_reset as _hours_until_weekly_reset
from pipeline.utils.db_errors import without_parameters

logger = logging.getLogger(__name__)


def _plan_time_snapshot() -> tuple[int, int] | None:
    """Return (milliseconds until weekly reset, week start in milliseconds).

    The probe's weekly_remains_time is a clock. Only the percentages report
    available quota. This optional measurement runs via asyncio.to_thread.
    """
    try:
        from pipeline.lyra.minimax_shared import probe_minimax_quota

        probe = probe_minimax_quota(force=True)
        remaining_ms = probe.get("weekly_remains_ms")
        week = probe.get("weekly_start_time")
        if remaining_ms is None or week is None:
            return None
        return int(remaining_ms), int(week)
    except Exception as exc:  # noqa: BLE001 — measurement must never break a run
        logger.warning("[THEO] plan clock probe failed: %s", exc)
        return None


def _save_plan_time(request_id: str, update: TextClause, values: dict[str, int]) -> None:
    """Write one optional clock snapshot in a transaction of its own.

    The run, its status and its charge never depend on it: a refused write is logged and
    the columns stay empty.
    """
    try:
        with get_session() as session:
            session.execute(update, {**values, "id": request_id})
            session.commit()
    except SQLAlchemyError as exc:
        logger.error("[THEO] %s plan clock not saved: %s", request_id, without_parameters(exc))


def _record_plan_time(request_id: str, plan_start: tuple[int, int] | None) -> None:
    """Keep the original millisecond units of both weekly clock snapshots."""
    plan_end = _plan_time_snapshot()
    if not plan_end:
        return
    _save_plan_time(
        request_id,
        text("UPDATE research_requests SET plan_weekly_remains_end = :bal WHERE id = :id"),
        {"bal": plan_end[0]},
    )
    if not plan_start:
        return
    if plan_start[1] != plan_end[1]:
        logger.info("[THEO] %s crossed the weekly reset", request_id)
        return
    logger.info(
        "[THEO] %s time until weekly reset: %d ms -> %d ms",
        request_id,
        plan_start[0],
        plan_end[0],
    )


def reserve_research_credits(session, user_id: str, hold: int | None = None) -> int | str:
    """Reserve a run in the caller's transaction. Return its hold or why it cannot start.

    A new run asks the account, and an unlimited one holds nothing. The submission stores
    the answer in research_requests.credit_hold (migration 0035). A retry passes that hold:
    a founder may have changed the account since, but the start of the run decides.
    """
    account = session.execute(
        text("""
            SELECT is_unlimited, credits - reserved_credits AS available
            FROM discord_users WHERE discord_id = :uid FOR UPDATE
        """),
        {"uid": user_id},
    ).fetchone()
    if account is None:
        return "Credit account unavailable."
    if hold is None:
        hold = 0 if account.is_unlimited else THEO_RESEARCH_COST
    if hold == 0:
        return hold
    if account.available < hold:
        return (
            f"Not enough credits. Research costs {hold} credits, "
            f"you have {account.available} available."
        )
    session.execute(
        text("""
            UPDATE discord_users SET reserved_credits = reserved_credits + :cost
            WHERE discord_id = :uid
        """),
        {"uid": user_id, "cost": hold},
    )
    return hold


def _start_hold(session, request_id: str) -> int | None:
    """Return the hold the run started with. Record it first if nobody did.

    credit_hold is NULL for a run that is older than migration 0035, for a batch row, and for
    a submission that an old API container took while the deploy was building. The founder's
    ledger names the flag at the start: credit_grants has one row per change. The last change
    up to the start set it, or else the first later change replaced it. Without any change
    the account is still as it was. None means that the account is gone.
    """
    return session.execute(
        text("""
            UPDATE research_requests r SET credit_hold = COALESCE(r.credit_hold, CASE
                WHEN r.is_batch OR COALESCE(
                    (SELECT g.reason = 'unlimited_set' FROM credit_grants g
                     WHERE g.user_id = u.id AND g.created_at <= r.created_at
                       AND g.reason IN ('unlimited_set', 'unlimited_removed')
                     ORDER BY g.created_at DESC LIMIT 1),
                    (SELECT g.reason = 'unlimited_removed' FROM credit_grants g
                     WHERE g.user_id = u.id AND g.created_at > r.created_at
                       AND g.reason IN ('unlimited_set', 'unlimited_removed')
                     ORDER BY g.created_at LIMIT 1),
                    u.is_unlimited
                ) THEN 0 ELSE :cost END)
            FROM discord_users u
            WHERE r.id = :id AND u.discord_id = r.user_id
            RETURNING r.credit_hold
        """),
        {"id": request_id, "cost": THEO_RESEARCH_COST},
    ).scalar()


def release_reservation_in_session(session, request_id: str) -> None:
    """Release the current credit reservation EXACTLY ONCE inside the
    caller's open transaction (no commit here — the caller owns it).

    Idempotent via research_requests.reservation_released (migration 0010,
    audit 2026-08-05): defer -> re-claim -> second defer/failure,
    stale-deferred cleanup, and DELETE-cancel can all call this for the same
    row. A deferred retry must acquire a new hold before it clears the flag.
    Duplicate releases cannot eat other requests' holds.

    Both the worker and DELETE /theo/research/{id} release atomically with
    the status change. The first release wins even when both observe a cancel.
    """
    row = session.execute(
        text("""
            UPDATE research_requests SET reservation_released = TRUE
            WHERE id = :id AND reservation_released = FALSE
            RETURNING user_id
        """),
        {"id": request_id},
    ).fetchone()
    if row is None:
        return  # already released (or unknown id) — exactly-once guard
    hold = _start_hold(session, request_id)
    if not hold:
        return  # started without a hold: what the account reserves belongs to other runs
    session.execute(
        text("""
            UPDATE discord_users SET reserved_credits = GREATEST(reserved_credits - :cost, 0)
            WHERE discord_id = :uid
        """),
        {"uid": row.user_id, "cost": hold},
    )


def _deduct_credits(session, request_id: str) -> None:
    """Charge a successful run the hold it started with, in its status transaction.

    A founder can lower the balance below the hold while the run is in progress. The run
    then takes what is left, because a balance is never negative (credits_non_negative).
    """
    session.execute(
        text("""
            UPDATE discord_users u SET credits = GREATEST(u.credits - r.credit_hold, 0)
            FROM research_requests r
            WHERE r.id = :id AND u.discord_id = r.user_id AND r.credit_hold > 0
        """),
        {"id": request_id},
    )


def _commit_outcome(session, request_id: str, written, status: str) -> str | None:
    """Settle only the transition that won against DELETE, then allow its live event."""
    if affected_rows(written):
        if status == "researched":
            _deduct_credits(session, request_id)
    else:
        current = session.execute(
            text("SELECT status FROM research_requests WHERE id = :id"),
            {"id": request_id},
        ).scalar()
        # DELETE cancels a running request first and removes it only on the next call.
        if current not in ("cancelled", None):
            logger.warning("[THEO] %s no longer running (status=%s)", request_id, current)
            return None
        status = "cancelled"
    release_reservation_in_session(session, request_id)
    session.commit()
    return status


def _finish_failed_run(
    request_id: str, status: str, message: str, duration_ms: int, ctx: Any
) -> str | None:
    """A raised quota error leaves progress in the DB and no returned context."""
    with get_session() as session:
        written = session.execute(
            text("""
                UPDATE research_requests
                SET status = :status, error_message = :msg, completed_at = NOW(),
                    duration_ms = :duration,
                    debug_log = COALESCE(CAST(:debug_log AS jsonb), debug_log),
                    total_tokens = COALESCE(:tokens, total_tokens),
                    llm_calls = COALESCE(:llm_calls, llm_calls),
                    sites_found = COALESCE(:sites, sites_found)
                WHERE id = :id AND status = 'running'
            """),
            {
                "status": status,
                "id": request_id,
                "msg": message,
                "duration": duration_ms,
                "debug_log": json.dumps(ctx.debug_log) if ctx is not None else None,
                "tokens": ctx.total_tokens if ctx is not None else None,
                "llm_calls": ctx.llm_call_count if ctx is not None else None,
                "sites": len(ctx.registry.sources) if ctx is not None else None,
            },
        )
        return _commit_outcome(session, request_id, written, status)


# Active supervised runs: request_id -> (task, is_batch). Capacity is
# THEO_PARALLEL_SLOTS with at most ONE batch run — the second slot exists so
# a website submission executes concurrently (full-speed lane) instead of
# waiting behind a 12-18h batch crawl (2026-07-26 two-lane design).
_active_runs: dict[str, tuple[asyncio.Task, bool]] = {}

# Per-request live events for SSE streaming (request_id -> list[dict])
_live_events: dict[str, list[dict]] = {}
_MAX_EVENTS_PER_REQUEST = 500
_MAX_LIVE_ENTRIES = 100

# Cross-process event transport (2026-09-11). The pipeline runs in the
# theo-worker container while GET /theo/research/{id}/stream is served by the
# api/api2 containers (THEO_WORKER_EXTERNAL=1), so the _live_events dict above
# is written in one process and read in another — it was always empty on the
# read side and every live view sat on "CONNECTING / AWAITING PIPELINE" until
# the stream's 5-minute idle timeout. Redis carries the events across: the
# worker RPUSHes, the API LRANGEs from its cursor.
#
# The list is the backlog too, so a browser opening mid-run replays everything
# so far instead of starting blind. TTL is refreshed on every push, so it
# expires relative to the LAST event rather than cutting a 72h batch run off
# mid-flight.
_EVENTS_KEY_PREFIX = "theo:events:"
_EVENTS_TTL_SECONDS = 24 * 3600

# Cap on the per-run in-memory pipeline_trace list (audit 2026-08-05): a
# 72h low-priority batch run emits events the whole time, so the list must
# be bounded. When the cap is exceeded the OLDEST entries are dropped.
_PIPELINE_TRACE_MAX = 5000

_shutdown = False


def live_event_buffer_full(count: int) -> bool:
    """The writer and stream cursor stop at the same bounded list length."""
    return count >= _MAX_EVENTS_PER_REQUEST


def _append_event(request_id: str, event: dict) -> None:
    """Append an event to the live events list with bounds checking.

    Mirrors into Redis so the api containers can stream it (see
    _EVENTS_KEY_PREFIX). The cap is enforced on the in-process list first and
    the Redis push follows it, so both sides hold the same N events and the
    reader's cursor stays valid.
    """
    events = _live_events.get(request_id)
    if events is None:
        return
    if live_event_buffer_full(len(events)):
        return
    events.append(event)

    client = get_redis_client()
    if client is None:
        return
    key = f"{_EVENTS_KEY_PREFIX}{request_id}"
    try:
        pipe = client.pipeline()
        pipe.rpush(key, json.dumps(event))
        pipe.expire(key, _EVENTS_TTL_SECONDS)
        pipe.execute()
    except Exception as exc:  # noqa: BLE001 — a live view must never kill a 15h run
        mark_redis_lost(f"theo event push {request_id}", exc)


def get_live_events(request_id: str, start: int = 0) -> list[dict]:
    """Return live events for a request from index `start` (for SSE streaming).

    Reads Redis when it is reachable — that is the only source that sees the
    theo-worker container's events. Without Redis the worker and the API are
    necessarily the same process (local dev), where the in-process list holds
    exactly the same data.
    """
    client = get_redis_client()
    if client is None:
        return _live_events.get(request_id, [])[start:]
    try:
        raw = client.lrange(f"{_EVENTS_KEY_PREFIX}{request_id}", start, -1)
    except Exception as exc:  # noqa: BLE001 — stream degrades, run continues
        mark_redis_lost(f"theo event read {request_id}", exc)
        return _live_events.get(request_id, [])[start:]
    return [json.loads(item) for item in raw]


def _drop_live_events(request_id: str) -> None:
    """Release a finished run's event buffer in both transports."""
    _live_events.pop(request_id, None)
    client = get_redis_client()
    if client is None:
        return
    try:
        client.delete(f"{_EVENTS_KEY_PREFIX}{request_id}")
    except Exception as exc:  # noqa: BLE001 — the TTL cleans up regardless
        mark_redis_lost(f"theo event drop {request_id}", exc)


def _failure_snapshot(ctx, status: str) -> dict:
    """Everything a dying run still holds in memory.

    Quota deaths are the common terminal state, and until now they discarded
    hours of completed research — angles and findings were only ever in RAM.
    A run ends at the dossier (research only since 2026-09-26), so there is
    no partial paper to keep.
    """
    from dataclasses import asdict

    return {
        "status": status,
        "error": ctx.error,
        "phase": getattr(ctx.phase, "value", str(ctx.phase)),
        "angles": [asdict(a) for a in getattr(ctx, "angles", None) or []],
        "specialist_analyses": getattr(ctx, "specialist_analyses", {}),
        "synthesis": getattr(ctx, "synthesis", {}),
        "cross_angle_connections": getattr(ctx, "cross_angle_connections", []),
        "debate_result": getattr(ctx, "debate_result", {}),
        "moderated_result": getattr(ctx, "moderated_result", {}),
    }


async def _persist_training_corpus(ctx, request_id: str, artifact: tuple[str, dict] | None) -> None:
    """Close out the run's training-corpus record: snippet documents and run links.

    Called only after the result (or failure) row is committed. `artifact` is
    the failure snapshot on the error paths and None on success: the dossier
    (registry, image pool, manifest) was written, loudly, by the DossierHandler
    before the run returned. This close-out is a passenger: a write failure
    here is logged loudly and dropped rather than raised.
    """
    try:
        from pipeline.lyra.training_corpus import persist_run_corpus, save_artifact

        if artifact is not None:
            kind, payload = artifact
            await asyncio.to_thread(save_artifact, request_id, kind, payload, "")
        stats = await asyncio.to_thread(persist_run_corpus, ctx, request_id)
        logger.info(
            "[THEO] %s corpus: %d documents, %d source links",
            request_id,
            stats["documents"],
            stats["links"],
        )
    except Exception as exc:
        logger.error(
            "[THEO] %s training-corpus write failed: %s", request_id, without_parameters(exc)
        )


def _notify_dossier_ready(request_id: str, question: str, summary: dict) -> None:
    """Tell the owner a dossier waits for the Claude write.

    The Discord embed goes out only when DISCORD_WEBHOOK_URL is set
    (send_discord_webhook returns False otherwise); the thinking_log event the
    caller writes for batch runs is the record that always exists.
    """
    from api.services.notify import send_discord_webhook

    counts = summary["counts"]
    archive = summary["archive"]
    send_discord_webhook(
        {
            "embeds": [
                {
                    "title": "Theo dossier ready — awaiting the Claude write",
                    "description": (
                        f"`{request_id}`\n**{question[:200]}**\n"
                        f"{counts['final_claims']} final claims · {counts['sources']} sources · "
                        f"{archive['full_text']}/{archive['cited_sources']} cited sources with full text"
                    ),
                    "color": 0x2ECC71,
                }
            ]
        }
    )


def _terminal_status_for_error(ctx) -> str:
    """Route a run that ended with ctx.error to its terminal status.

    'cancelled' wins (user intent), then 'deferred' for quota deaths
    (ctx.quota_exhausted is set by EventBus.emit — the exception itself
    never propagates), then 'failed' for everything real.
    """
    if "cancelled" in ctx.error.lower():
        return "cancelled"
    if getattr(ctx, "quota_exhausted", False):
        return "deferred"
    return "failed"


def _claim_request(request_id: str) -> Literal["running", "failed"] | None:
    """Claim the request and restore a deferred attempt's hold in one transaction."""
    with get_session() as session:
        # A DELETE or another worker may have won since the poll loop's SELECT.
        # The lock owns this row until the credit decision commits.
        row = session.execute(
            text("""
                SELECT user_id, reservation_released FROM research_requests
                WHERE id = :id AND status IN ('queued', 'deferred')
                FOR UPDATE
            """),
            {"id": request_id},
        ).fetchone()
        if row is None:
            return None
        hold = _start_hold(session, request_id)
        if row.reservation_released:
            denial = reserve_research_credits(session, row.user_id, hold)
            if isinstance(denial, str):
                session.execute(
                    text("""
                        UPDATE research_requests SET status = 'failed', error_message = :msg,
                            completed_at = NOW()
                        WHERE id = :id
                    """),
                    {"id": request_id, "msg": denial},
                )
                session.commit()
                logger.warning("[THEO] Retry refused for %s: %s", request_id, denial)
                return "failed"
        # started_at is the batch pacing clock: only a run that starts may move it.
        session.execute(
            text("""
                UPDATE research_requests SET status = 'running', started_at = NOW(),
                    reservation_released = FALSE, error_message = NULL, completed_at = NULL,
                    -- The clocks measure one attempt. A reading this one misses stays missing.
                    plan_weekly_remains_start = NULL, plan_week_start_ms = NULL,
                    plan_weekly_remains_end = NULL
                WHERE id = :id
            """),
            {"id": request_id},
        )
        session.commit()
        return "running"


def _schedule_event_cleanup(request_id: str) -> None:
    """Leave the final event in the stream until subscribers can read it."""
    try:
        asyncio.get_running_loop().call_later(10, _drop_live_events, request_id)
    except RuntimeError:
        _drop_live_events(request_id)


def _announce_outcome(request_id: str, status: str, batch_question: str | None = None) -> None:
    """Notify subscribers only after the outcome and credits have committed."""
    _append_event(request_id, {"type": "done", "status": status})
    if status == "researched":
        return
    if batch_question is not None:
        from pipeline.lyra.thinking_log import log_thinking

        log_thinking(
            "run_event",
            f"Research {status}: {batch_question[:200]}",
            {"request_id": request_id, "failed": True},
        )
    # Deferred work keeps its claim on the frontier until its retry.
    if status in ("cancelled", "failed"):
        from pipeline.lyra.research_graph import reset_node_for_failed_request

        reset_node_for_failed_request(request_id)


async def _process_request(
    request_id: str,
    question: str,
    specialist_options: dict | None = None,
    is_batch: bool = False,
) -> None:
    """Process a single research request using the V2 convergence pipeline."""
    logger.info(f"[THEO] Starting request {request_id}")

    claim = _claim_request(request_id)
    if claim is None:
        logger.info("[THEO] Request %s no longer claimable — skipping.", request_id)
        return

    # Register live events buffer before pipeline starts so SSE streaming works
    # immediately. Clear first: a deferred run re-claimed after the quota
    # back-off would otherwise append onto the abandoned attempt's Redis list,
    # replaying dead events and desyncing the two transports' event counts.
    _drop_live_events(request_id)
    _live_events[request_id] = []

    batch_question = question if is_batch else None
    if claim == "failed":
        _schedule_event_cleanup(request_id)
        _announce_outcome(request_id, claim, batch_question)
        return

    pipeline_trace: list[dict] = []
    # (ctx, duration_ms, status written) once the research-only result is committed.
    researched: tuple[Any, int, bool] | None = None
    start = time.monotonic()
    plan_start = await asyncio.to_thread(_plan_time_snapshot)
    if plan_start:
        _save_plan_time(
            request_id,
            text("""
                UPDATE research_requests
                SET plan_weekly_remains_start = :bal, plan_week_start_ms = :week
                WHERE id = :id
            """),
            {"bal": plan_start[0], "week": plan_start[1]},
        )

    def trace(event: dict) -> None:
        pipeline_trace.append(event)
        # Cap the in-memory trace: a multi-day batch run emits events for
        # 72h+ and the list would otherwise grow unbounded in worker memory.
        # Oldest entries drop first. (The DB flush caps separately — this
        # bound is only about the worker process's RAM.)
        if len(pipeline_trace) > _PIPELINE_TRACE_MAX:
            del pipeline_trace[: len(pipeline_trace) - _PIPELINE_TRACE_MAX]

    def emit(event: dict) -> None:
        _append_event(request_id, event)
        trace(event)

    ctx: Any = None
    try:
        force_include = (specialist_options or {}).get("force_include", [])
        force_exclude = (specialist_options or {}).get("force_exclude", [])
        video_ids = (specialist_options or {}).get("video_ids", [])
        web_urls = (specialist_options or {}).get("web_urls", [])
        disabled_adapters = (specialist_options or {}).get("disabled_adapters", [])

        from pipeline.lyra.convergence_orchestrator import ConvergenceOrchestrator

        orchestrator = ConvergenceOrchestrator()
        ctx = await orchestrator.run(
            question,
            emit,
            request_id=request_id,
            force_include=force_include,
            force_exclude=force_exclude,
            video_ids=video_ids,
            web_urls=web_urls,
            disabled_adapters=disabled_adapters,
            # UI submissions run at full speed (a human is waiting); only
            # batch rows crawl at low priority.
            low_priority=is_batch,
        )

        duration_ms = int((time.monotonic() - start) * 1000)
        await asyncio.to_thread(_record_plan_time, request_id, plan_start)

        if ctx.error:
            status = _finish_failed_run(
                request_id, _terminal_status_for_error(ctx), ctx.error, duration_ms, ctx
            )
        else:
            # Include the terminal event in the saved trace. The live stream
            # receives it only if this transition and the charge both commit.
            trace({"type": "done", "status": "researched"})
            with get_session() as session:
                written = session.execute(
                    text("""
                        UPDATE research_requests
                        SET status = 'researched',
                            result_json = :result,
                            pipeline_trace = :trace,
                            debug_log = :debug_log,
                            total_tokens = :tokens,
                            llm_calls = :llm_calls,
                            duration_ms = :duration,
                            sites_found = :sites,
                            tools_used = :tools,
                            completed_at = NOW()
                        WHERE id = :id AND status = 'running'
                    """),
                    {
                        "id": request_id,
                        "result": json.dumps({"dossier": ctx.dossier_summary, "title": None}),
                        "trace": json.dumps(pipeline_trace),
                        "debug_log": json.dumps(ctx.debug_log),
                        "tokens": ctx.total_tokens,
                        "llm_calls": ctx.llm_call_count,
                        "duration": duration_ms,
                        "sites": len(ctx.registry.sources),
                        "tools": len(ctx.specialist_analyses),
                    },
                )
                status = _commit_outcome(session, request_id, written, "researched")
            researched = (ctx, duration_ms, status == "researched")

    except Exception as exc:
        from pipeline.lyra.minimax_limiter import (
            InsufficientQuotaError,
            QuotaExhaustedError,
        )

        is_quota_error = isinstance(exc, (InsufficientQuotaError, QuotaExhaustedError))
        duration_ms = int((time.monotonic() - start) * 1000)
        error = without_parameters(exc)
        if is_quota_error:
            logger.warning("[THEO] Quota hit on request %s: %s", request_id, error)
        else:
            logger.error("[THEO] Unexpected error for request %s", request_id, exc_info=error)
        status = _finish_failed_run(
            request_id, "deferred" if is_quota_error else "failed", str(error), duration_ms, ctx
        )

    finally:
        _schedule_event_cleanup(request_id)

    if status is not None:
        _announce_outcome(request_id, status, batch_question)
        if status == "cancelled":
            logger.info("[THEO] Request %s cancelled by user", request_id)
        elif ctx is not None and ctx.error:
            log = logger.warning if status == "deferred" else logger.error
            log("[THEO] Request %s %s: %s", request_id, status, ctx.error)

    if ctx is not None and ctx.error:
        # Only this process holds the run's material. It is saved even if the row is gone.
        snapshot = _failure_snapshot(ctx, _terminal_status_for_error(ctx))
        await _persist_training_corpus(ctx, request_id, ("failure_snapshot", snapshot))

    if researched is not None:
        await _close_out_researched(request_id, question, is_batch, *researched)


async def _close_out_researched(
    request_id: str, question: str, is_batch: bool, ctx: Any, duration_ms: int, written: bool
) -> None:
    """What follows a committed research-only run: the corpus snippets, the graph node, the
    thinking-log event and the owner notice.

    Outside the run's failure handling on purpose: the dossier and the 'researched' status
    are committed, so a failure here is raised (the supervisor logs it with its traceback)
    and never rewrites the row to 'failed' or hands its graph node back to the frontier.
    """
    summary = ctx.dossier_summary
    # Snippet documents + run links (the dossier itself is already written).
    await _persist_training_corpus(ctx, request_id, None)
    if not written:
        logger.warning(
            "[THEO] Request %s was no longer 'running' at research end (cancelled "
            "mid-run?): the dossier stays in research_artifacts, the status was not written.",
            request_id,
        )
        return
    logger.info(
        "[THEO] Request %s researched in %dms (%d tokens), dossier artifact %s",
        request_id,
        duration_ms,
        ctx.total_tokens,
        summary["artifact_id"],
    )
    if is_batch:
        # The frontier topic is researched; its paper follows in a Claude session.
        from pipeline.lyra.research_graph import mark_node_explored

        mark_node_explored(request_id)

        from pipeline.lyra.thinking_log import log_thinking

        log_thinking(
            "run_event",
            f"Dossier ready: {question[:200]}",
            {
                "request_id": request_id,
                "event": "dossier_ready",
                "final_claims": summary["counts"]["final_claims"],
            },
        )
    _notify_dossier_ready(request_id, question, summary)


# Hard ceiling on a single research run. The user's explicit guidance is that
# research QUALITY (sources, citations, image grounding) is paramount — the
# pipeline must be free to do as many saturation rounds + cross-pollinations as
# the angles need. Since 2026-07-26 runs crawl at low priority (~12-18h normal,
# quota troughs stack on top) against a 72h orchestrator deadline
# (ResearchConfig.deadline_hours) that force-finishes gracefully. This worker
# ceiling sits just above it as the stuck-process safety net — it must only
# fire when the orchestrator's own deadline handling is itself wedged.
_REQUEST_TIMEOUT_SECONDS = 73 * 3600  # 73 hours (orchestrator deadline + 1h)

# --- Stall detection -------------------------------------------------------
# A healthy run flushes climbing counters to the DB every ~30s
# (convergence_orchestrator._flush_progress_to_db). A stalled run — e.g. M3
# structured-output never letting an angle saturate — freezes those counters
# while still heartbeating, so it would otherwise sit until the hard
# timeout above and hold the single worker slot the whole time. We cancel a run
# whose counters show ZERO movement for _STALL_GRACE_SECONDS. Because the signal
# is "no progress" (not wall-clock), a slow-but-healthy long run that keeps
# advancing is never killed early.
_STALL_GRACE_SECONDS = 2700  # 45 min of zero progress => stalled
_STALL_POLL_SECONDS = 180  # re-check the DB counters every 3 min


class _StallDetected(Exception):
    """Raised when a running request stops making any progress."""


def _limiter_frozen() -> bool:
    """True while the MiniMax limiter is quota-frozen. Used by the stall
    guard: frozen counters during a quota pause are expected, not a stall."""
    try:
        from pipeline.lyra.minimax_limiter import limiter

        return limiter.is_frozen()
    except Exception:  # noqa: BLE001 — a read failure must not kill the guard
        return False


def _read_limiter_activity(is_batch: bool) -> int | None:
    """The limiter's lifetime request count — a liveness signal for the
    stall guard (2026-07-19). The DB progress counters only flush on event
    emissions, and event gaps stretch past the stall grace when the
    limiter crawls after a quota trough (observed live: 16min gap at
    delay 42s / concurrency 2; ee3493e8 on 07-13 was killed at 45min with
    349 calls / 1M tokens on the clock — almost certainly a healthy
    crawling run, not a hang). A climbing count means LLM calls are
    flowing, so the run is NOT stalled regardless of the DB sig. Caveat:
    the counters are process-wide per lane, so a true stall is only
    detected once that lane goes quiet — the 73h hard timeout backstops
    that corner."""
    try:
        from pipeline.lyra.minimax_limiter import limiter

        stats = limiter.stats
        # Lane-aware (2026-07-26): a batch run reads its own crawl-lane
        # counter — otherwise a concurrent full-speed UI run would keep
        # total_requests climbing and mask a genuinely stalled batch run.
        return stats["low_lane_calls"] if is_batch else stats["total_requests"]
    except Exception:  # noqa: BLE001 — a read failure must not kill the guard
        return None


def _mark_failed_running(request_id: str, msg: str) -> bool:
    """Mark a still-'running' request failed and release its credit reservation.

    False if the database refused the write. A request that already ended keeps its outcome.
    """
    try:
        with get_session() as session:
            written = session.execute(
                text(
                    "UPDATE research_requests SET status = 'failed', "
                    "error_message = :msg, completed_at = NOW() "
                    "WHERE id = :id AND status = 'running'"
                ),
                {"id": request_id, "msg": msg},
            )
            status = _commit_outcome(session, request_id, written, "failed")
    except Exception as exc:
        logger.warning(
            "[THEO] Failed to mark request %s as failed: %s", request_id, without_parameters(exc)
        )
        return False
    if status is not None:
        _announce_outcome(request_id, status)
    return True


# Seconds before each further try. A restarting database is back within them.
_FAILED_WRITE_RETRY_S = (10, 60, 300)


async def _settle_failed_run(request_id: str, msg: str) -> None:
    """Mark a run failed, and try again while the database refuses the write.

    The run keeps its slot meanwhile. A row that stays 'running' keeps its credit hold too,
    until the next worker start puts it back into the queue.
    """
    for wait in (*_FAILED_WRITE_RETRY_S, None):
        if _mark_failed_running(request_id, msg):
            return
        if wait is not None:
            await asyncio.sleep(wait)
    logger.error(
        "[THEO] Request %s stays 'running' with its credit hold until the worker restarts: "
        "the database refused every write of its failure.",
        request_id,
    )


def _read_progress_sig(request_id: str) -> tuple | None:
    """(llm_calls, total_tokens, sites_found, tools_used) from the DB, or None."""
    try:
        with get_session() as session:
            row = session.execute(
                text(
                    "SELECT llm_calls, total_tokens, sites_found, tools_used "
                    "FROM research_requests WHERE id = :id"
                ),
                {"id": request_id},
            ).fetchone()
        return (row.llm_calls, row.total_tokens, row.sites_found, row.tools_used) if row else None
    except Exception as exc:
        logger.warning("[THEO] progress read failed for %s: %s", request_id, exc)
        return None


async def _run_with_stall_guard(
    request_id: str, question: str, specialist_options: dict | None, is_batch: bool
) -> None:
    """Run a request, cancelling it if its progress counters freeze.

    Raises ``_StallDetected`` when no counter has moved for
    ``_STALL_GRACE_SECONDS``; a still-advancing run is left alone no matter how
    long it takes.
    """
    task = asyncio.create_task(_process_request(request_id, question, specialist_options, is_batch))
    last_sig = _read_progress_sig(request_id)
    last_activity = _read_limiter_activity(is_batch)
    last_change = time.monotonic()
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=_STALL_POLL_SECONDS)
            if task in done:
                return task.result()
            sig = _read_progress_sig(request_id)
            activity = _read_limiter_activity(is_batch)
            now = time.monotonic()
            if sig is not None and sig != last_sig:
                last_sig, last_change = sig, now
            elif _limiter_frozen():
                # Quota pause: the run's LLM calls are sleeping inside the
                # frozen limiter, so counters CANNOT move. Known cause, not
                # a stall — reset the clock so the pause doesn't accumulate
                # toward the grace window.
                last_change = now
            elif activity is not None and activity != last_activity:
                # LLM calls are flowing even though no event has flushed
                # the DB counters yet — a slow phase (e.g. post-trough
                # crawl), not a stall (2026-07-19).
                last_change = now
            elif (now - last_change) >= _STALL_GRACE_SECONDS:
                logger.error(
                    "[THEO] Request %s no progress for %ss (sig=%s) — cancelling stalled run.",
                    request_id,
                    _STALL_GRACE_SECONDS,
                    last_sig,
                )
                task.cancel()
                try:
                    await task
                except BaseException:  # noqa: BLE001 — swallow CancelledError + cleanup errors
                    pass
                raise _StallDetected
            if activity is not None:
                last_activity = activity
    finally:
        if not task.done():
            task.cancel()


# --- Batch pacing gate (2026-07-04) ----------------------------------------
# Batch tasks (is_batch=TRUE) start at most once per THEO_MIN_TASK_INTERVAL_S,
# start-to-start. The clock is MAX(started_at) over ALL tasks — a manual UI
# run burns the same shared quota, so it pushes the next batch slot back. UI
# rows themselves bypass the gate entirely (they are is_batch=FALSE in the
# claim query). DB-based, so the pacing survives worker restarts and deploys.


def _batch_gate_open(last_start_age_s: float | None, min_interval_s: float) -> bool:
    """True when a batch task may start: nothing ever started, or the most
    recent start is at least min_interval_s ago."""
    return last_start_age_s is None or last_start_age_s >= min_interval_s


# 10-min cache for the measured batch-run duration — the poll loop calls the
# gate every ~3s and the average only moves when a paper completes.
_avg_run_cache: tuple[float, float] | None = None


def _avg_batch_run_hours() -> float | None:
    """Measured wall-clock hours of one research-only batch run: the average of
    the last 5 batch rows that ended with a dossier (status 'researched', or
    'completed' after the Claude publish, which keeps result_json['dossier']).
    duration_ms includes crawl-lane pacing and quota sleeps. Full-pipeline runs
    (no 'dossier' key) are excluded: their 4h of M3 writing no longer happens.
    Use THEO_RUN_EST_HOURS without history. A failed read blocks batch starts."""
    global _avg_run_cache
    from api.services.theo_config import THEO_RUN_EST_HOURS

    now = time.monotonic()
    if _avg_run_cache and now - _avg_run_cache[1] < 600:
        return _avg_run_cache[0]
    hours = THEO_RUN_EST_HOURS
    try:
        with get_session() as session:
            avg_ms = session.execute(
                text("""
                    SELECT AVG(duration_ms) FROM (
                        SELECT duration_ms FROM research_requests
                        WHERE is_batch = TRUE AND status IN ('completed', 'researched')
                          AND duration_ms IS NOT NULL
                          AND result_json::jsonb -> 'dossier' IS NOT NULL
                        ORDER BY completed_at DESC LIMIT 5
                    ) recent
                """)
            ).scalar()
        if avg_ms:
            hours = float(avg_ms) / 3_600_000
    except Exception as exc:
        logger.warning("[THEO] batch run duration read failed: %s", exc)
        return None
    _avg_run_cache = (hours, now)
    return hours


def _batch_claim_allowed(
    gate_open: bool,
    tier: str,
    weekly_pct: float | None,
    now_utc: datetime | None = None,
    avg_run_hours: float | None = None,
) -> bool:
    """Batch rows need an open pacing gate, a positively HEALTHY watchdog,
    and an end-of-week start that the weekly budget can afford (2026-08-04).

    The weekly MiniMax budget resets Monday 00:00 UTC; batch runs spend the
    week's SURPLUS instead of starving Lyra and interactive research right
    after the reset. Two adaptive conditions, env-tunable:

    1. Window: at most THEO_BATCH_MAX_DAYS_TO_RESET days before the reset
       (default 3 = Friday 00:00 UTC) — surplus is use-it-or-lose-it there.
    2. Budget: the weekly remaining must cover the share of one research run
       that burns BEFORE the reset (uniform burn at the measured pace of recent
       research-only batch runs) plus the Lyra reserve for every remaining day. The
       weekend's LAST run may cross the reset — it finishes on Monday's
       fresh budget, and the window condition keeps Monday itself free of
       NEW starts. What must never happen is the weekly hitting 0%
       mid-run: that aborts the run (error 2056) and freezes everything
       else on the shared plan with it.

    UNKNOWN tier (no probe yet / watchdog down) and a missing weekly value
    block: batch runs never start blind (2026-07-19). The tier ladder is
    the deeper backstop — weekly <= QUOTA_WEEKLY_FREEZE_PCT reads
    EXHAUSTED and never claims."""
    from api.services.theo_config import (
        THEO_BATCH_MAX_DAYS_TO_RESET,
        THEO_LYRA_DAILY_RESERVE_PCT,
        THEO_RUN_COST_PCT,
    )

    if not gate_open or tier != theo_quota_monitor.TIER_HEALTHY:
        return False
    if weekly_pct is None:
        return False
    hours_left = _hours_until_weekly_reset(now_utc or datetime.now(UTC))
    days_left = hours_left / 24
    if days_left > THEO_BATCH_MAX_DAYS_TO_RESET:
        return False
    run_hours = avg_run_hours if avg_run_hours is not None else _avg_batch_run_hours()
    if run_hours is None:
        return False
    run_hours = max(run_hours, 0.1)
    pre_reset_share = min(1.0, hours_left / run_hours)
    required = pre_reset_share * THEO_RUN_COST_PCT + days_left * THEO_LYRA_DAILY_RESERVE_PCT
    return weekly_pct >= required


def _batch_pacing_open() -> bool:
    """Only a successful MAX returning SQL NULL establishes that no run has started."""
    try:
        with get_session() as session:
            age_s = session.execute(
                text("SELECT EXTRACT(EPOCH FROM (NOW() - MAX(started_at))) FROM research_requests")
            ).scalar_one()
    except Exception as exc:
        logger.warning("[THEO] last-start read failed: %s", exc)
        return False
    return _batch_gate_open(float(age_s) if age_s is not None else None, THEO_MIN_TASK_INTERVAL_S)


def _watchdog_inputs() -> tuple[str, float | None]:
    """Feeder and poller share the same quota snapshot and unknown-state policy."""
    try:
        watchdog = theo_quota_monitor.get_watchdog_state()
        return watchdog["tier"], watchdog.get("weekly_remaining_percent")
    except Exception as exc:
        logger.warning("[THEO] watchdog read failed: %s", exc)
        return theo_quota_monitor.TIER_UNKNOWN, None


async def _poll_loop() -> None:
    """Main polling loop — picks up queued requests and processes them."""
    print("[THEO] Worker poll loop started", flush=True)
    logger.info("[THEO] Worker poll loop started")
    gate_was_open: bool | None = None
    while not _shutdown:
        _touch_worker_heartbeat()
        try:
            # Quota watchdog gate (2026-06-28). When the tier is EXHAUSTED
            # the limiter is already frozen, so any run we pick up would
            # sleep inside the limiter from its very first LLM call. Sleep
            # and skip; the watchdog lifts the gate once the window has
            # recovered past QUOTA_RESUME_PCT.
            tier, weekly_pct = _watchdog_inputs()
            if tier == theo_quota_monitor.TIER_EXHAUSTED:
                await asyncio.sleep(QUOTA_PROBE_INTERVAL_S)
                continue
            # Batch pacing: while the gate is closed (or the watchdog is not
            # positively HEALTHY, or the weekly budget won't fit a whole
            # paper, or it is not an end-of-week start day), batch rows are
            # invisible to the claim query below — a younger UI row still
            # gets picked up immediately.
            gate_open = _batch_pacing_open()
            batch_allowed = _batch_claim_allowed(gate_open, tier, weekly_pct)
            if gate_open != gate_was_open:
                logger.info(
                    "[THEO] Batch pacing gate %s (min start-to-start interval %ss, "
                    "tier=%s, weekly=%s%%)",
                    "OPEN" if gate_open else "CLOSED",
                    THEO_MIN_TASK_INTERVAL_S,
                    tier,
                    weekly_pct,
                )
                gate_was_open = gate_open

            # Prune finished supervisors (defensive — _supervise removes
            # itself in its finally; this also catches cancelled tasks).
            for rid in [r for r, (t, _b) in _active_runs.items() if t.done()]:
                _active_runs.pop(rid, None)

            if len(_active_runs) >= THEO_PARALLEL_SLOTS:
                await asyncio.sleep(3)
                continue

            # Two-lane slot rule: at most ONE batch run at a time — the
            # remaining slot is reserved for interactive (UI) submissions.
            batch_running = any(b for (_t, b) in _active_runs.values())
            batch_claimable = batch_allowed and not batch_running

            # Find the oldest runnable request. 'queued' = freshly submitted;
            # 'deferred' = quota hit earlier, ready for a retry after the 5min
            # back-off window. Without the timestamp check a deferred row would
            # get re-claimed on the very next poll iteration and re-defer
            # immediately, creating a tight loop. Rows already being processed
            # are excluded in-process — the run only flips the DB row to
            # 'running' asynchronously, so the claim query alone would
            # re-claim it on the next iteration.
            active_ids = list(_active_runs.keys()) or [""]
            with get_session() as session:
                row = session.execute(
                    text("""
                        SELECT id::text, question, specialist_options, is_batch
                        FROM research_requests
                        WHERE (status = 'queued'
                               OR (status = 'deferred'
                                   AND completed_at < NOW() - (:backoff_s * INTERVAL '1 second')))
                          AND (is_batch = FALSE OR :batch_claimable)
                          AND NOT (id::text = ANY(:active_ids))
                        -- UI submissions (is_batch=FALSE) always outrank the
                        -- batch backlog: without this, a fresh UI task sorted
                        -- behind 47 July batch rows on created_at alone.
                        ORDER BY is_batch ASC, created_at ASC
                        LIMIT 1
                    """),
                    {
                        "batch_claimable": batch_claimable,
                        "active_ids": active_ids,
                        "backoff_s": DEFERRED_RETRY_BACKOFF_S,
                    },
                ).fetchone()

            if row:
                task = asyncio.create_task(
                    _supervise(row.id, row.question, row.specialist_options, bool(row.is_batch))
                )
                _active_runs[row.id] = (task, bool(row.is_batch))
                logger.info(
                    "[THEO] Claimed %s (batch=%s) — %d/%d slots busy",
                    row.id,
                    bool(row.is_batch),
                    len(_active_runs),
                    THEO_PARALLEL_SLOTS,
                )
                # Inter-claim backoff (2026-06-29): give the watchdog probe
                # time to flag DEGRADED/EXHAUSTED before the next claim.
                from api.services.theo_config import THEO_INTER_TASK_BACKOFF_S

                await asyncio.sleep(THEO_INTER_TASK_BACKOFF_S)
            else:
                await asyncio.sleep(3)  # No work — wait before polling again

        except Exception as e:
            logger.error(f"[THEO] Poll loop error: {e}", exc_info=True)
            await asyncio.sleep(5)


async def _supervise(
    request_id: str, question: str, specialist_options: dict | None, is_batch: bool
) -> None:
    """Run one request to completion with timeout + stall handling.

    Runs as its own task so the poll loop keeps claiming: a full-speed UI
    run executes concurrently with a crawling batch run."""
    try:
        try:
            await asyncio.wait_for(
                _run_with_stall_guard(request_id, question, specialist_options, is_batch),
                timeout=_REQUEST_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.error(
                "[THEO] Request %s exceeded %ss hard timeout — marking failed.",
                request_id,
                _REQUEST_TIMEOUT_SECONDS,
            )
            await _settle_failed_run(
                request_id,
                f"Request exceeded {_REQUEST_TIMEOUT_SECONDS}s timeout and was force-cancelled.",
            )
        except _StallDetected:
            logger.error(
                "[THEO] Request %s stalled (no progress for %ss) — marking failed.",
                request_id,
                _STALL_GRACE_SECONDS,
            )
            await _settle_failed_run(
                request_id,
                f"Request made no progress for {_STALL_GRACE_SECONDS}s "
                "(stalled) and was cancelled.",
            )
        except Exception as exc:
            logger.error(
                "[THEO] Supervisor for %s crashed", request_id, exc_info=without_parameters(exc)
            )
            # The run may have ended without an outcome, because the database refused the write
            # with its log and result. This one carries neither.
            await _settle_failed_run(
                request_id,
                f"The run ended with an internal error ({type(exc).__name__}) "
                "before its outcome was saved.",
            )
    finally:
        _active_runs.pop(request_id, None)


async def _maybe_run_thinking_pass() -> None:
    """Nightly thinking pass (Mon-Thu 02-05 UTC): miner + curator.

    `thinking_window_open` is checked FIRST and needs no DB access — the
    window is shut ~93% of the week, so most feeder polls return here
    without ever touching the database. Only inside the window do we read
    thinking_log for the last pass timestamp (coerced to tz-aware UTC: the
    column is `timestamp without time zone`, and thinking_pass_due requires
    aware datetimes on both sides — a naive value raises TypeError) and
    apply the 20h cooldown via thinking_pass_due().
    """
    from datetime import UTC as _UTC
    from datetime import datetime as _dt

    from pipeline.lyra.curator import (
        run_curator_pass,
        thinking_pass_due,
        thinking_window_open,
    )

    now = _dt.now(_UTC)
    if not thinking_window_open(now):
        return

    with get_session() as session:
        last_curator = session.execute(
            text("SELECT MAX(created_at) AS ts FROM thinking_log WHERE kind = 'curator'")
        ).fetchone()
    last_ts = last_curator.ts.replace(tzinfo=_UTC) if last_curator and last_curator.ts else None
    if thinking_pass_due(now, last_ts):
        logger.info("[THINK] Nightly thinking pass starting")
        # Pathological ceiling: a frozen limiter can hold this to_thread
        # call up to _QUOTA_WAIT_MAX_S (6h, minimax_limiter.py) before
        # QuotaExhaustedError unwinds it — accepted risk. The feeder's
        # injector/enqueue work catches up next iteration, and
        # run_curator_pass's failure row still closes the 20h gate either
        # way (it never raises past this call).
        await asyncio.to_thread(run_curator_pass)


_FEEDER_BACKLOG_SQL = text("""
    SELECT
        COUNT(*) FILTER (WHERE is_batch = TRUE
                           AND status IN ('queued', 'running', 'deferred')) AS pending,
        COUNT(*) FILTER (WHERE status = 'researched') AS unwritten
    FROM research_requests
""")


def _read_feeder_backlog() -> tuple[int, int]:
    """(batch rows queued/running/deferred, dossiers awaiting the Claude write)."""
    with get_session() as session:
        row = session.execute(_FEEDER_BACKLOG_SQL).one()
    return int(row.pending), int(row.unwritten)


def _feeder_may_enqueue(pending: int, unwritten: int, cap: int) -> bool:
    """The feeder adds a frontier topic only to an empty batch queue, and only while
    fewer than `cap` researched dossiers wait for a write (spec 2.4)."""
    return pending == 0 and unwritten < cap


async def _feeder_loop() -> None:
    """Keep the batch queue fed from the knowledge-graph frontier.

    Every 10 min: when no batch row is queued/running/deferred, fewer than
    THEO_MAX_UNWRITTEN_DOSSIERS dossiers wait for the Claude write, and the
    batch gate inputs allow a start, promote the best frontier node to a queued
    research_request. Source injectors run hourly from the same loop (cheap
    SQL only). Pre-existing batch rows always drain first — the feeder only
    acts on an EMPTY batch queue.
    """
    import uuid as _uuid

    injector_last = 0.0
    full_ingest_last: float | None = None
    while not _shutdown:
        try:
            now = time.monotonic()
            if now - injector_last >= 3600:
                from pipeline.lyra.graph_injectors import run_all_injectors

                await asyncio.to_thread(run_all_injectors)
                injector_last = now
            # Full structural ingest (sites, periods, empires, stories,
            # videos, journals, entities): once at startup — so a deploy
            # refreshes the graph without manual steps — then nightly.
            if full_ingest_last is None or now - full_ingest_last >= 24 * 3600:
                from pipeline.lyra.graph_full_ingest import run_full_ingest

                await asyncio.to_thread(run_full_ingest)
                full_ingest_last = now

            # Nightly thinking pass (Mon-Thu 02-05 UTC): miner + curator.
            # last_pass comes from thinking_log so restarts don't double-run.
            await _maybe_run_thinking_pass()

            pending, unwritten = _read_feeder_backlog()
            if unwritten >= THEO_MAX_UNWRITTEN_DOSSIERS:
                logger.info(
                    "[THEO] Feeder paused: %d dossiers await the Claude write (cap %d)",
                    unwritten,
                    THEO_MAX_UNWRITTEN_DOSSIERS,
                )
            if _feeder_may_enqueue(pending, unwritten, THEO_MAX_UNWRITTEN_DOSSIERS):
                # Mirror the claim-side gating so we never enqueue into a
                # quota wall — the row would only sit and count against the
                # pacing clock.
                tier, weekly_pct = _watchdog_inputs()
                gate_open = _batch_pacing_open()
                if _batch_claim_allowed(gate_open, tier, weekly_pct):
                    from api.services.theo_config import THEO_FEEDER_USER_ID
                    from pipeline.lyra.research_graph import (
                        allow_synthesis,
                        link_node_to_request,
                        pick_next_frontier_topic,
                        question_for_node,
                        recent_batch_seed_kinds,
                    )

                    with get_session() as session:
                        recent_kinds = recent_batch_seed_kinds(session)
                        node = pick_next_frontier_topic(
                            session, include_synthesis=allow_synthesis(recent_kinds)
                        )
                        if node:
                            request_id = str(_uuid.uuid4())
                            session.execute(
                                text("""
                                    INSERT INTO research_requests
                                        (id, user_id, question, effort, status, is_batch)
                                    VALUES
                                        (CAST(:id AS uuid), :uid, :question, 'high',
                                         'queued', TRUE)
                                """),
                                {
                                    "id": request_id,
                                    "uid": THEO_FEEDER_USER_ID,
                                    "question": question_for_node(node),
                                },
                            )
                            session.commit()
                            link_node_to_request(node["id"], request_id, session)

                            from pipeline.lyra.thinking_log import log_thinking

                            log_thinking(
                                "run_event",
                                f"Queued from frontier: {node['label'][:200]}",
                                {"request_id": request_id, "kind": node["kind"]},
                            )
                            logger.info(
                                "[THEO] Feeder queued %s from frontier node %r",
                                request_id,
                                node["label"][:80],
                            )
        except Exception as exc:  # noqa: BLE001 — the feeder must keep running
            logger.error("[THEO] Feeder loop error: %s", exc)
        await asyncio.sleep(600)


async def cleanup_stale_deferred() -> None:
    """Fail out research requests stuck in 'deferred' too long.

    Runs hourly. A 'deferred' request is one that hit a quota exhaustion
    (2026-06-28 plan) and is waiting for its quota window to reset.
    If quota does not recover within DEFERRED_MAX_AGE_HOURS, the request
    is marked 'failed' with a clear reason so the queue does not grow
    forever. The user's reserved credits are released.
    """
    from api.services.theo_config import DEFERRED_MAX_AGE_HOURS
    from pipeline.lyra.research_graph import reset_node_for_failed_request

    reason = (
        f"Quota did not recover within {DEFERRED_MAX_AGE_HOURS} hours "
        f"after the run was deferred. Marked failed to keep the queue bounded."
    )
    while not _shutdown:
        try:
            with get_session() as session:
                # A concurrent retry can win until this UPDATE owns the row.
                # Only reset the nodes and holds of requests that actually expired.
                expired = session.execute(
                    text("""
                        UPDATE research_requests
                        SET status = 'failed', error_message = :msg, completed_at = NOW()
                        WHERE status = 'deferred'
                          AND completed_at < NOW() - (:hours * INTERVAL '1 hour')
                        RETURNING id::text
                    """),
                    {"msg": reason, "hours": DEFERRED_MAX_AGE_HOURS},
                ).fetchall()
                for row in expired:
                    release_reservation_in_session(session, row.id)
                    # Reset before commit so a dead request cannot strand its node.
                    reset_node_for_failed_request(row.id)
                session.commit()
            if expired:
                logger.warning(
                    "[THEO] Marked %d stale-deferred request(s) failed (>%dh without quota recovery).",
                    len(expired),
                    DEFERRED_MAX_AGE_HOURS,
                )
        except Exception as e:
            logger.warning(f"[THEO] Stale-deferred cleanup error: {e}")
        # Never sleep with a transaction open. It blocks schema changes.
        await asyncio.sleep(3600)  # Every hour


_HEARTBEAT_FILE = Path("/tmp/theo_worker_heartbeat")  # noqa: S108 — container scratch


def _touch_worker_heartbeat() -> None:
    """Refresh the liveness file the theo-worker container's healthcheck reads.

    The poll loop wakes every few seconds and sleeps at most 60s (EXHAUSTED
    tier), so a file older than the compose threshold means the loop is
    wedged — not merely idle. Crash-safe by contract: liveness reporting must
    never be the thing that kills the worker.
    """
    try:
        _HEARTBEAT_FILE.touch()
    except OSError as exc:
        logger.debug("[THEO] heartbeat touch failed: %s", exc)


def stop_worker() -> None:
    """Ask every worker loop to exit at its next iteration.

    Used by the standalone worker container's SIGTERM handler
    (scripts/run_theo_worker.py); inside the API process the lifespan simply
    tears the task down.
    """
    global _shutdown
    _shutdown = True


async def start_worker() -> None:
    """Start the Theo worker background tasks."""
    global _shutdown
    _shutdown = False

    # Recover orphaned requests left in 'running' state from a previous crash
    try:
        with get_session() as session:
            result = session.execute(
                text("UPDATE research_requests SET status = 'queued' WHERE status = 'running'")
            )
            session.commit()
            recovered = affected_rows(result)
            if recovered:
                logger.info(f"[THEO] Recovered {recovered} orphaned running request(s)")
    except Exception as e:
        logger.warning(f"[THEO] Recovery check failed: {e}")

    async def _safe_poll_loop() -> None:
        """Wrapper that restarts _poll_loop on crash."""
        while not _shutdown:
            try:
                await _poll_loop()
            except Exception as exc:
                logger.error(f"[THEO] Poll loop crashed, restarting in 10s: {exc}", exc_info=True)
                await asyncio.sleep(10)

    asyncio.create_task(_safe_poll_loop())
    asyncio.create_task(_feeder_loop())
    asyncio.create_task(cleanup_stale_deferred())
    # Quota watchdog (2026-06-28 plan): a background daemon that probes
    # the MiniMax Token Plan, classifies both windows, freezes the
    # limiter on EXHAUSTED, and sends a Discord webhook on transitions.
    # The poll loop above also consults get_watchdog_state() and skips
    # pickup while EXHAUSTED, so this is the *active* half of the
    # self-throttling story.
    theo_quota_monitor.start_watchdog()
    print("[THEO] Background worker tasks created", flush=True)
    logger.info("[THEO] Background worker tasks created")
