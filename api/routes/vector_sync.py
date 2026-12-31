"""Vector DB (Qdrant) sync status and reindex endpoints.

One reindex at a time across BOTH API instances. api and api2 each start the nightly
scheduler, and both logged "Starting nightly auto-reindex" at 03:00 UTC (plan 10.7): two
build_lyra_index.py runs over the same collection, twice the Voyage calls for whatever
changed. The runs are now serialised by a Postgres advisory lock (REINDEX_LOCK, see
api/services/background_jobs.InstanceLock) held for the whole run, manual POST /reindex
included; the nightly loser skips, and a nightly run that finds the night's run already
completed by the other instance skips as well.
"""

import asyncio
import json
import logging
import sys
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from api.services.background_jobs import InstanceLock, lock_is_held
from api.services.jwt_auth import require_founder
from pipeline.database import DiscordUser, get_session
from pipeline.research_html_renderer import PUBLIC_PAPER_WHERE
from pipeline.utils.public_sites import has_indexable_description, not_retired

router = APIRouter()
logger = logging.getLogger(__name__)

# ─── Module-level reindex state ──────────────────────────────────────────────
_reindex_state: dict = {
    "running": False,
    "started_at": None,
    "collection": None,
    "last_completed_at": None,
    "last_duration_seconds": None,
    "last_result": None,
}

# Nightly scheduler state
_nightly_task: asyncio.Task | None = None
_next_run_utc: str | None = None

NIGHTLY_HOUR_UTC = 3  # 3:00 AM UTC

#: Advisory-lock name that serialises every reindex across the API instances.
REINDEX_LOCK = "vector-reindex"


def _last_reindex(session) -> dict:
    """A poll on either instance sees the latest full or single-collection run."""
    row = session.execute(
        text(
            "SELECT last_completed_at, last_duration_seconds, last_result FROM vector_sync_state "
            "WHERE last_completed_at IS NOT NULL ORDER BY last_completed_at DESC LIMIT 1"
        )
    ).fetchone()
    completed = result = None
    if row is not None:
        completed = row.last_completed_at.isoformat()
        if row.last_completed_at.tzinfo is None:
            completed += "Z"
        # Older rows appended exception text or child output after the first colon.
        if row.last_result is not None:
            result = row.last_result.partition(":")[0]
    return {
        "last_completed_at": completed,
        "last_duration_seconds": row.last_duration_seconds if row is not None else None,
        "last_result": result,
    }


def _persist_state(collection: str):
    """Save reindex completion to the database."""
    try:
        with get_session() as session:
            session.execute(
                text("""
                    INSERT INTO vector_sync_state (collection, last_completed_at, last_duration_seconds, last_result)
                    VALUES (:col, :ts, :dur, :res)
                    ON CONFLICT (collection) DO UPDATE
                    SET last_completed_at = :ts, last_duration_seconds = :dur, last_result = :res
                """),
                {
                    "col": collection,
                    "ts": datetime.now(UTC),
                    "dur": _reindex_state["last_duration_seconds"],
                    "res": _reindex_state["last_result"],
                },
            )
            session.commit()
    except Exception as e:
        logger.warning(f"[VECTOR-SYNC] Failed to persist state: {e}")


def _qdrant_counts(names: Iterable[str]) -> dict[str, int] | None:
    """Only a successful listing can establish that a collection is absent."""
    from api.services.lyra_embeddings import get_qdrant_client

    try:
        client = get_qdrant_client()
        existing = {c.name for c in client.get_collections().collections}
        counts = {}
        for name in names:
            for collection in (name, f"{name}_local"):
                if collection in existing:
                    count = client.get_collection(collection).points_count
                    if count is None:
                        raise ValueError(f"No point count for {collection}")
                    counts[collection] = count
        return counts
    except Exception as exc:
        logger.warning("[VECTOR-SYNC] Cannot read Qdrant counts (%s)", type(exc).__name__)
        return None


class ReindexRequest(BaseModel):
    collection: str | None = (
        None  # "sites" | "news" | "transcripts" | "articles" | "empires" | "research" | "film_facts" | None (all)
    )
    rebuild: bool = False


# ─── GET /status ─────────────────────────────────────────────────────────────
@router.get("/status")
async def vector_sync_status():
    """Compare PostgreSQL row counts with Qdrant point counts."""
    status = await asyncio.to_thread(_read_vector_status)
    enabled = _nightly_task is not None and not _nightly_task.done()
    status["auto_reindex"] = {
        "enabled": enabled,
        "next_run_utc": _next_run_utc if enabled else None,
    }
    return status


def _read_vector_status() -> dict:
    """Keep synchronous source counts and service probes off the API event loop."""
    from api.services.lyra_tools import load_seshat_polities

    # PG counts
    with get_session() as session:
        pg_sites = session.execute(
            text(
                "SELECT COUNT(*) FROM unified_sites us WHERE "
                + has_indexable_description("us")
                + " AND "
                + not_retired("us")
            )
        ).scalar_one()
        pg_news = session.execute(text("SELECT COUNT(*) FROM news_items")).scalar_one()
        pg_transcripts = session.execute(
            text("SELECT COUNT(*) FROM news_videos WHERE transcript_text IS NOT NULL")
        ).scalar_one()
        pg_articles = session.execute(text("SELECT COUNT(*) FROM news_articles")).scalar_one()
        pg_research = session.execute(
            text("SELECT COUNT(*) FROM research_requests r WHERE " + PUBLIC_PAPER_WHERE)
        ).scalar_one()
        pg_film_facts = session.execute(
            text(
                "SELECT COUNT(*) FROM film_facts f JOIN film_knowledge k USING (film) "
                "WHERE f.withdrawn_reason IS NULL AND k.withdrawn_reason IS NULL"
            )
        ).scalar_one()
        # Per instance the in-memory flag only knows its own runs; the lock knows both.
        reindex_running = lock_is_held(session, REINDEX_LOCK)
        last_reindex = _last_reindex(session)

    # Empire boundary counts (static GeoJSON files, not in Qdrant)
    meta_path = (
        Path(__file__).resolve().parents[2] / "public" / "data" / "historical" / "metadata.json"
    )
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    empire_count = meta["totalEmpires"]
    boundary_count = sum(emp["yearCount"] for region in meta["empires"].values() for emp in region)

    # Build collection status for both backends
    _pg_counts = {
        "sites": pg_sites,
        "news": pg_news,
        "transcripts": pg_transcripts,
        "articles": pg_articles,
        "empires": len(load_seshat_polities()),
        "research": pg_research,
        "film_facts": pg_film_facts,
    }
    _no_delta = {
        "transcripts",
        "articles",
        "research",
    }  # chunk counts aren't comparable to PG counts

    qdrant_counts = _qdrant_counts(_pg_counts)
    collections_status = {}
    for name, pg in _pg_counts.items():
        # The API keeps numeric fields offline. Only online counts have a meaningful delta.
        voyage_count = qdrant_counts.get(name, 0) if qdrant_counts is not None else 0
        local_count = qdrant_counts.get(f"{name}_local", 0) if qdrant_counts is not None else 0
        entry: dict = {
            "pg_count": pg,
            # Flat fields for frontend (voyage as primary)
            "qdrant_count": voyage_count,
            # Per-backend detail
            "voyage": {"qdrant_count": voyage_count},
            "local": {"qdrant_count": local_count},
        }
        if name in _no_delta:
            entry["note"] = "Qdrant count is chunks, PG count is source rows — delta not comparable"
            entry["delta"] = None
        else:
            entry["delta"] = pg - voyage_count if qdrant_counts is not None else None
            entry["voyage"]["delta"] = entry["delta"]
            entry["local"]["delta"] = pg - local_count if qdrant_counts is not None else None
        collections_status[name] = entry

    return {
        "qdrant_available": qdrant_counts is not None,
        "collections": collections_status,
        "empires": {
            "empire_count": empire_count,
            "boundary_count": boundary_count,
        },
        "reindex": {
            "running": reindex_running,
            "started_at": _reindex_state["started_at"],
            "collection": _reindex_state["collection"],
            **last_reindex,
        },
    }


# ─── POST /reindex ──────────────────────────────────────────────────────────
@router.post("/reindex")
async def vector_reindex(
    body: ReindexRequest,
    _user: DiscordUser = Depends(require_founder),
):
    """Trigger a background reindex of Qdrant collections (founders only).

    409 while a reindex runs on either API instance (the advisory lock is the arbiter).
    """
    lock = InstanceLock(REINDEX_LOCK)
    if not await asyncio.to_thread(lock.try_acquire):
        raise HTTPException(status_code=409, detail="Reindex already running")

    cmd = [sys.executable, "scripts/build_lyra_index.py"]
    if body.collection:
        cmd += ["--collection", body.collection]
    if body.rebuild:
        cmd.append("--rebuild")

    _reindex_state["running"] = True
    _reindex_state["started_at"] = datetime.now(UTC).isoformat()
    _reindex_state["collection"] = body.collection or "all"

    asyncio.create_task(_run_reindex_sequence([cmd], lock))

    return {
        "status": "started",
        "collection": body.collection or "all",
        "rebuild": body.rebuild,
    }


async def _run_reindex_sequence(cmds: list[list[str]], lock: InstanceLock):
    """Run one or more build_lyra_index.py invocations sequentially.

    ``lock`` is held by the caller and released here, when the run is over.
    """
    collection = _reindex_state["collection"] or "all"
    start = time.monotonic()
    result = "success"
    try:
        for cmd in cmds:
            # Child diagnostics stay in the container logs, outside the public status.
            proc = await asyncio.create_subprocess_exec(*cmd)
            try:
                await proc.communicate()
            finally:
                # The lock stands for the child too: a run that is cut short ends it before
                # the outer finally lets the other instance start.
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode != 0:
                # The public status column is varchar(200). Never expose a child's stderr.
                result = f"failed (exit {proc.returncode})"
                logger.error("[VECTOR-SYNC] Reindex %s", result)
    except asyncio.CancelledError:
        result = "cancelled"
        raise
    except Exception as exc:
        result = f"error: {type(exc).__name__}"
        logger.error("[VECTOR-SYNC] Reindex %s", result)
    finally:
        try:
            _reindex_state["last_result"] = result
            _reindex_state["last_completed_at"] = datetime.now(UTC).isoformat()
            _reindex_state["last_duration_seconds"] = round(time.monotonic() - start)
            _reindex_state["running"] = False
            _reindex_state["started_at"] = None
            _reindex_state["collection"] = None
            _persist_state(collection)
        finally:
            await asyncio.to_thread(lock.release)


# ─── Nightly auto-reindex scheduler ─────────────────────────────────────────
def _nightly_already_ran(scheduled_for: datetime) -> bool:
    """Whether a full reindex SUCCEEDED at or after this night's scheduled start.

    The advisory lock stops two runs that overlap. This stops the second of two that
    do not: the other instance's run takes ~30 s, and a loop that woke late would find
    the lock free again and index a second time. A failed run does not count - the
    state row records it with its error as last_result, and the late instance gets to
    try again, as it did before the lock existed.
    """
    with get_session() as session:
        last = session.execute(
            text(
                "SELECT last_completed_at FROM vector_sync_state "
                "WHERE collection = 'all' AND last_result = 'success'"
            )
        ).scalar()
    # The column is a naive timestamp in UTC (the database runs in Etc/UTC).
    return last is not None and last >= scheduled_for.astimezone(UTC).replace(tzinfo=None)


def _seconds_until_next(hour_utc: int, minute_utc: int = 0) -> float:
    """Seconds from now until the next occurrence of hour_utc:minute_utc UTC."""
    now = datetime.now(UTC)
    target = now.replace(hour=hour_utc, minute=minute_utc, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def nightly_reindex_once(scheduled_for: datetime) -> str:
    """One nightly run, unless another instance has it or already had it tonight.

    Returns "locked" (the other instance is running it), "done" (tonight's run already
    completed) or "ran".
    """
    lock = InstanceLock(REINDEX_LOCK)
    if not await asyncio.to_thread(lock.try_acquire):
        logger.info("[VECTOR-SYNC] Nightly reindex skipped — running on another instance")
        return "locked"
    try:
        already_ran = await asyncio.to_thread(_nightly_already_ran, scheduled_for)
    except BaseException:
        # Never leave the lock held on an error path: it would block every reindex on
        # both instances until this process exits.
        await asyncio.to_thread(lock.release)
        raise
    if already_ran:
        await asyncio.to_thread(lock.release)
        logger.info("[VECTOR-SYNC] Nightly reindex skipped — tonight's run already done")
        return "done"

    logger.info("[VECTOR-SYNC] Starting nightly auto-reindex")
    _reindex_state["running"] = True
    _reindex_state["started_at"] = datetime.now(UTC).isoformat()
    _reindex_state["collection"] = "all"
    await _run_reindex_sequence([[sys.executable, "scripts/build_lyra_index.py"]], lock)
    return "ran"


async def schedule_nightly_reindex():
    """Loop forever: sleep until 3:00 AM UTC, then trigger a full incremental reindex."""
    global _next_run_utc
    while True:
        try:
            wait = _seconds_until_next(NIGHTLY_HOUR_UTC)
            scheduled_for = datetime.now(UTC) + timedelta(seconds=wait)
            _next_run_utc = scheduled_for.isoformat()
            logger.info(
                f"[VECTOR-SYNC] Next nightly reindex at {_next_run_utc} ({wait / 3600:.1f}h from now)"
            )
            await asyncio.sleep(wait)
            await nightly_reindex_once(scheduled_for)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"[VECTOR-SYNC] Nightly loop error: {e}")
            _reindex_state["running"] = False
            await asyncio.sleep(60)


def start_nightly_scheduler():
    """Create the nightly scheduler task. Call from lifespan."""
    global _nightly_task
    _nightly_task = asyncio.create_task(schedule_nightly_reindex())
    logger.info("[VECTOR-SYNC] Nightly auto-reindex scheduler started")
