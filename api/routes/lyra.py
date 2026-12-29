"""
Lyra Chat API Routes.

Endpoints:
- POST /lyra/chat         — Discord OAuth login required, Anthropic cloud (Haiku)
- GET  /lyra/queue-status — Queue length, inference status
"""

import json
import logging
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationInfo, field_validator

from api.services.chat_credits import (
    available_credits,
    charge_chat,
    limit_chat_history,
    refund_chat_deposit,
    take_chat_deposit,
)
from api.services.jwt_auth import get_current_user
from api.services.lyra_queue import lyra_queue
from api.services.lyra_router import RequestContext, route_request
from api.services.rate_limiter import RateLimiter, get_client_ip
from pipeline.database import DiscordUser as DBUser
from pipeline.database import get_session as get_db_session

logger = logging.getLogger(__name__)

router = APIRouter()

_chat_limiter = RateLimiter(max_requests=15, window_seconds=60, namespace="lyra_chat")

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class _ImagePayload(BaseModel):
    """Single base64 image in a Lyra chat request."""

    data: str = Field(
        ...,
        max_length=2_000_000,
        pattern=r"^data:image/(png|jpeg|gif|webp);base64,",
        description="data:image/...;base64,...",
    )


class _HistoryMessage(BaseModel):
    """Single message in conversation history."""

    role: str = Field(..., pattern=r"^(user|assistant)$")
    content: str = Field(..., max_length=4000)


class LyraChatRequest(BaseModel):
    """Request body for Lyra chat (login required, no Turnstile)."""

    message: str = Field(..., min_length=1, max_length=4000)
    images: list[_ImagePayload] | None = Field(
        default=None, max_length=5, description="Base64 images"
    )
    context_type: str = Field(
        default="global",
        pattern=r"^(global|site|empire|news)$",
        description="Where chat was opened: global, site, empire, news",
    )
    context_id: str | None = Field(
        default=None, max_length=100, description="UUID of site, empire polity ID, or news item ID"
    )
    context_year: int | None = Field(default=None, description="Year for empire context")
    history: list[_HistoryMessage] | None = Field(
        default=None, max_length=50, description="Conversation history [{role, content}]"
    )
    backend: str = Field(
        default="anthropic",
        max_length=32,
        description="AI backend (ignored — always routes to Anthropic cloud)",
    )
    citations: bool = Field(
        default=True,
        description="Whether to include specific video headlines and article titles in citations",
    )
    web_search: bool = Field(
        default=False,
        description="Enable Anthropic server-side web search (costs extra credits)",
    )

    @field_validator("context_id")
    @classmethod
    def validate_context_id(cls, value: str | None, info: ValidationInfo) -> str | None:
        """Validate deep links before taking a deposit or starting retrieval."""
        if value is not None:
            if info.data.get("context_type") == "site":
                return str(uuid.UUID(value))
            if info.data.get("context_type") == "news":
                return str(int(value))
        return value


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/chat")
async def lyra_chat(request: LyraChatRequest, req: Request):
    """
    Chat with Lyra. Requires Discord login. Anthropic cloud (Haiku) backend only.

    Returns SSE stream with token, sites, done events.
    """
    if not _chat_limiter.check(get_client_ip(req)):
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a moment.")

    user = get_current_user(req)

    # Route request to Anthropic cloud
    ctx = route_request(request.backend, request.message)

    return _handle_cloud_backend(request, user, ctx)


@router.get("/queue-status")
async def queue_status(req: Request):
    """Queue status."""
    return JSONResponse(lyra_queue.get_status())


# ---------------------------------------------------------------------------
# Cloud backend (paid, credit-based)
# ---------------------------------------------------------------------------


def _handle_cloud_backend(request: LyraChatRequest, user, ctx: RequestContext) -> StreamingResponse:
    """Credit-based flow for Anthropic cloud."""
    with get_db_session() as session:
        db_user = session.query(DBUser).filter(DBUser.id == user.id).with_for_update().first()
        if not db_user:
            raise HTTPException(status_code=402, detail="No credits remaining")

        # Unlimited users bypass credit deduction
        if db_user.is_unlimited:
            return _stream_response(
                message=request.message,
                images=[img.model_dump() for img in request.images] if request.images else None,
                history=[h.model_dump() for h in request.history] if request.history else None,
                context_type=request.context_type,
                context_id=request.context_id,
                context_year=request.context_year,
                citations=request.citations,
                web_search=request.web_search,
                ctx=ctx,
            )

        if not take_chat_deposit(db_user):
            raise HTTPException(status_code=402, detail="No credits remaining")

        deposit_remaining = available_credits(db_user)

    # Anti-exploit: limit history length for low-credit users to bound max cost
    history = [h.model_dump() for h in request.history] if request.history else None
    return _stream_response_with_credits(
        user_id=user.id,
        message=request.message,
        images=[img.model_dump() for img in request.images] if request.images else None,
        history=limit_chat_history(history, deposit_remaining),
        context_type=request.context_type,
        context_id=request.context_id,
        context_year=request.context_year,
        citations=request.citations,
        web_search=request.web_search,
        ctx=ctx,
    )


def _stream_response(
    message: str,
    images: list[dict] | None,
    history: list[dict] | None,
    context_type: str,
    context_id: str | None,
    context_year: int | None,
    citations: bool = True,
    web_search: bool = False,
    ctx: RequestContext | None = None,
) -> StreamingResponse:
    """Create an SSE streaming response from the Lyra agent (no credits tracking)."""

    async def generate():
        try:
            from api.services.lyra_agent import run_agent_stream

            async for chunk in run_agent_stream(
                message=message,
                images=images,
                history=history,
                context_type=context_type,
                context_id=context_id,
                context_year=context_year,
                citations=citations,
                ctx=ctx,
                web_search=web_search,
            ):
                event_type = chunk.get("type", "token")
                yield f"event: {event_type}\ndata: {json.dumps(chunk)}\n\n"

        except Exception as e:
            logger.error(f"Lyra stream error: {e}", exc_info=True)
            yield f"event: error\ndata: {json.dumps({'type': 'error', 'error': 'An internal error occurred'})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _stream_response_with_credits(
    user_id: uuid.UUID,
    message: str,
    images: list[dict] | None,
    history: list[dict] | None,
    context_type: str,
    context_id: str | None,
    context_year: int | None,
    citations: bool = True,
    web_search: bool = False,
    ctx: RequestContext | None = None,
) -> StreamingResponse:
    """Create an SSE streaming response with atomic credit reconciliation on completion.

    The caller has already pre-deducted 1 credit as a deposit. On the `done` event,
    we calculate the real cost and reconcile: deduct the remainder or refund overpayment.
    """

    async def generate():
        settled = False
        new_achievements: list = []
        try:
            from api.services.lyra_agent import run_agent_stream

            async for chunk in run_agent_stream(
                message=message,
                images=images,
                history=history,
                context_type=context_type,
                context_id=context_id,
                context_year=context_year,
                citations=citations,
                ctx=ctx,
                web_search=web_search,
            ):
                event_type = chunk.get("type", "token")

                # Intercept "done" event to reconcile credits and log usage
                if event_type == "done":
                    # Collect tool metadata from done event for achievement context
                    tool_meta = {}
                    meta = chunk["metadata"]
                    for key in (
                        "site_ids_found",
                        "countries_found",
                        "periods_found",
                        "tool_calls_count",
                        "history_length",
                    ):
                        if key in meta:
                            tool_meta[key] = meta[key]

                    credits_used, credits_remaining, new_achievements, chat_streak = (
                        _reconcile_credits(
                            user_id=user_id,
                            tokens=meta["tokens"],
                            context_type=context_type,
                            has_images=bool(images),
                            tool_metadata=tool_meta,
                        )
                    )

                    settled = True
                    meta["credits_used"] = credits_used
                    meta["credits_remaining"] = credits_remaining
                    meta["chat_streak"] = chat_streak

                yield f"event: {event_type}\ndata: {json.dumps(chunk)}\n\n"

                # Emit achievements SSE event if any were unlocked
                if event_type == "done" and new_achievements:
                    yield f"event: achievements\ndata: {json.dumps({'type': 'achievements', 'achievements': new_achievements})}\n\n"

        except Exception as e:
            logger.error(f"Lyra stream error: {e}", exc_info=True)
            yield f"event: error\ndata: {json.dumps({'type': 'error', 'error': 'An internal error occurred'})}\n\n"
        finally:
            # Only a committed reconciliation consumes the deposit. This covers
            # both a failed final write and a client disconnect (GeneratorExit).
            if not settled:
                try:
                    refund_chat_deposit(user_id)
                except Exception:
                    logger.error("Failed to refund deposit after stream abort", exc_info=True)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _reconcile_credits(
    user_id: uuid.UUID,
    tokens: dict,
    context_type: str = "global",
    has_images: bool = False,
    tool_metadata: dict | None = None,
) -> tuple[int, int, list[dict], int]:
    """Commit usage, the debit, achievements and the chat streak together."""
    with get_db_session() as session:
        charged, remaining = charge_chat(session, user_id, tokens)

        # Build enriched context for achievement checks
        from api.cardgame.achievements import check_achievements

        ctx: dict = {
            "context_type": context_type,
            "has_images": has_images,
        }
        if tool_metadata:
            ctx.update(tool_metadata)

        unlocked = check_achievements(
            session,
            user_id,
            "lyra_chat",
            context=ctx,
        )

        # Track chat streak
        _update_chat_streak(session, user_id)

        # Read back streak for frontend
        from api.cardgame.models import CardPlayerStats

        ps = session.get(CardPlayerStats, user_id)
        streak = (ps.feature_flags or {}).get("lyra_chat_streak", 0) if ps else 0

    return charged, remaining, unlocked, streak


def _update_chat_streak(session: "Session", user_id: uuid.UUID) -> None:  # type: ignore[name-defined]  # noqa: F821
    """Update daily chat streak in CardPlayerStats.feature_flags."""
    from datetime import UTC, datetime, timedelta

    from api.cardgame.models import CardPlayerStats

    ps = session.get(CardPlayerStats, user_id)
    if not ps:
        return

    flags = ps.feature_flags or {}
    today_date = datetime.now(UTC).date()
    today = today_date.isoformat()
    last_chat = flags.get("lyra_last_chat_date")

    if last_chat == today:
        return  # already chatted today

    yesterday = (today_date - timedelta(days=1)).isoformat()
    if last_chat == yesterday:
        flags["lyra_chat_streak"] = flags.get("lyra_chat_streak", 0) + 1
    else:
        flags["lyra_chat_streak"] = 1

    flags["lyra_last_chat_date"] = today
    ps.feature_flags = flags
    from sqlalchemy.orm.attributes import flag_modified

    flag_modified(ps, "feature_flags")
