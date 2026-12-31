"""The film studio's address: it delivers the checked facts of our films and asks how they stand.

Internal, with STUDIO_KNOWLEDGE_KEY in the X-Internal-Key header. The contract is
docs/procedures/FILM_KNOWLEDGE.md, the rules of a delivery are
pipeline/lyra/film_knowledge_rules.py. A delivery writes only the film_* tables. No page changes.
"""

import asyncio
import hmac
import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from api.services import film_fact_index
from pipeline.database import SessionLocal, get_db
from pipeline.lyra import film_knowledge
from pipeline.lyra.film_knowledge_rules import (
    DeliveryRefused,
    Withdrawal,
    read_delivery,
    site_prefix_of_page,
)

logger = logging.getLogger(__name__)
router = APIRouter()

#: nginx passes no larger body on (its default, 1 MiB).
MAX_BYTES = 1024 * 1024


def require_studio_key(request: Request) -> None:
    """Fails closed: 503 while no key is configured, 403 for a wrong or missing one."""
    expected = os.getenv("STUDIO_KNOWLEDGE_KEY", "")
    if not expected:
        raise HTTPException(status_code=503, detail="STUDIO_KNOWLEDGE_KEY not configured")
    provided = request.headers.get("X-Internal-Key", "")
    if not hmac.compare_digest(provided.encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="Invalid internal key")


async def _body(request: Request) -> Any:
    """The JSON body, read only as far as the limit."""
    received = bytearray()
    async for chunk in request.stream():
        received += chunk
        if len(received) > MAX_BYTES:
            raise HTTPException(status_code=413, detail=f"More than {MAX_BYTES} bytes")
    try:
        payload = json.loads(received)
    except (ValueError, RecursionError) as exc:
        raise DeliveryRefused([f"the body is no JSON: {exc}"]) from None
    if not isinstance(payload, dict):
        raise DeliveryRefused(["the body is no JSON object"])
    return payload


def _store(payload: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    got = read_delivery(payload)
    now = datetime.now(UTC)
    with SessionLocal() as session:
        if isinstance(got, Withdrawal):
            answer = film_knowledge.withdraw(session, got, now)
        else:
            answer = film_knowledge.store(session, got, now)
        if dry_run:
            session.rollback()
            answer["receipt"] = None
        else:
            session.commit()
    return {**answer, "dry_run": dry_run}


def _index(film: str) -> None:
    """After the answer. The facts are stored, so a failure here is no failed delivery: the
    dashboard shows fewer indexed facts than stand, and the nightly run brings them in."""
    try:
        film_fact_index.sync(film)
    except Exception:
        logger.exception("The facts of film %s are stored but not indexed", film)


@router.post("/knowledge", dependencies=[Depends(require_studio_key)])
async def receive_knowledge(request: Request, background: BackgroundTasks, dry_run: bool = False):
    """Take the facts of one film. The same delivery twice changes nothing."""
    try:
        answer = await asyncio.to_thread(_store, await _body(request), dry_run)
    except DeliveryRefused as exc:
        return JSONResponse(status_code=422, content={"problems": exc.problems})
    if not dry_run:
        # Also for an unchanged delivery: sending again is how a studio repairs a missed index.
        background.add_task(_index, answer["film"])
    return answer


@router.get("/knowledge", dependencies=[Depends(require_studio_key)])
def knowledge_state(db: Session = Depends(get_db)):
    """How every film's facts stand, for the studio's dashboard."""
    state = film_knowledge.overview(db, datetime.now(UTC))
    indexed = film_fact_index.counts([film["film"] for film in state["films"]])
    for film in state["films"]:
        film["indexed"] = indexed[film["film"]] if indexed is not None else None
    state["totals"]["indexed"] = sum(indexed.values()) if indexed is not None else None
    return state


@router.get("/knowledge/page", dependencies=[Depends(require_studio_key)])
def page_fields(site_page: str, db: Session = Depends(get_db)):
    """The present fields of a site page, which the page notes are compared with."""
    prefix = site_prefix_of_page(site_page)
    fields = film_knowledge.page_fields(db, prefix) if prefix else None
    if fields is None:
        raise HTTPException(status_code=404, detail="No site page of ours")
    return fields
