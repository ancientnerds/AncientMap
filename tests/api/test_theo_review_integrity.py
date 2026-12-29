# SPDX-License-Identifier: AGPL-3.0-only
"""Research review must use live roles, a readable result and the current block."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from api.routes import theo
from api.services import theo_blocks, theo_worker
from tests.fake_sql import OrmSession, RecordingSession

REQ = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def owner():
    return SimpleNamespace(
        id=1,
        discord_id="owner",
        username="researcher",
        avatar_hash=None,
        roles=["researcher", "founder"],
    )


@pytest.mark.parametrize(
    "reply",
    [
        None,
        httpx.Response(404),
        httpx.Response(503),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"roles": "researcher"}),
        httpx.Response(200, json={"roles": []}),
    ],
    ids=["not-configured", "left-guild", "unavailable", "missing", "malformed", "revoked"],
)
async def test_cached_roles_never_authorize_review(monkeypatch, owner, reply):
    monkeypatch.setattr(theo, "THEO_RESEARCHER_ROLE_ID", "researcher")
    monkeypatch.setattr(theo, "DISCORD_BOT_TOKEN", "configured" if reply is not None else "")

    async def get(*args, **kwargs):
        assert reply is not None
        return reply

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    monkeypatch.setattr(theo, "get_session", lambda: nullcontext(OrmSession([[]])))

    with pytest.raises(HTTPException) as exc:
        await theo._require_fresh_researcher(owner)
    assert exc.value.status_code == 403
    assert (await theo.theo_me(owner))["has_researcher_role"] is False


async def test_only_live_roles_reach_the_founder_override(monkeypatch, owner):
    monkeypatch.setattr(theo, "THEO_RESEARCHER_ROLE_ID", "researcher")
    monkeypatch.setattr(theo, "DISCORD_BOT_TOKEN", "configured")

    async def get(*args, **kwargs):
        return httpx.Response(200, json={"roles": ["researcher"]})

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    session = OrmSession([[owner]])
    session.commit = lambda: None
    monkeypatch.setattr(theo, "get_session", lambda: nullcontext(session))
    assert await theo._require_fresh_researcher(owner) == ["researcher"]
    # Changing the stored role list here would hide a tier transition from the
    # OAuth callback, which also maintains the user's credit grant anchor.
    assert owner.roles == ["researcher", "founder"]


async def test_audio_generation_rechecks_revoked_researcher_role(monkeypatch, owner):
    async def revoked(user):
        return []

    monkeypatch.setattr(theo, "_refresh_roles", revoked)
    monkeypatch.setattr(theo, "get_session", lambda: nullcontext(OrmSession([[]])))
    with pytest.raises(HTTPException) as exc:
        await theo.request_audio(REQ, owner)
    assert exc.value.status_code == 403


@pytest.mark.parametrize("raw", [None, "", '{"private":', '["private"]', "null"])
@pytest.mark.parametrize("action", ["approve", "edit", "blocks", "public"])
async def test_bad_stored_results_are_never_replaced(monkeypatch, owner, raw, action):
    row = SimpleNamespace(
        id=REQ,
        user_id=owner.discord_id,
        status="completed",
        is_public=action == "public",
        result_json=raw,
        question="Why?",
        slug="why",
        published_by="author",
        published_at=None,
        sites_found=3,
        tools_used=1,
        duration_ms=10,
    )
    session = RecordingSession({"FROM research_requests": [row]})
    monkeypatch.setattr(theo, "get_session", lambda: session)

    async def fresh_roles(user):
        return ["researcher"]

    monkeypatch.setattr(theo, "_require_fresh_researcher", fresh_roles)
    with pytest.raises(HTTPException) as exc:
        if action == "approve":
            await theo.approve_research(REQ, owner)
        elif action == "edit":
            await theo.edit_research(REQ, theo.EditReportRequest(report="A new report"), owner)
        elif action == "blocks":
            await theo.get_research_blocks(REQ, owner)
        else:
            await theo.get_public_research("why")

    assert exc.value.status_code == 500
    assert "private" not in exc.value.detail
    assert session.commits == 0
    assert not any("UPDATE" in sql for sql in session.statements())


async def test_a_queued_request_has_no_result_yet(monkeypatch, owner):
    row = SimpleNamespace(
        id=REQ,
        user_id=owner.discord_id,
        status="queued",
        is_public=False,
        slug=None,
        result_json=None,
        question="Why?",
        pipeline_trace=None,
        sites_found=0,
        tools_used=0,
        total_tokens=0,
        llm_calls=0,
        duration_ms=None,
        error_message=None,
        debug_log=None,
        created_at=None,
        completed_at=None,
    )
    session = RecordingSession({"FROM research_requests": [row]})
    monkeypatch.setattr(theo, "get_session", lambda: session)
    monkeypatch.setattr(theo, "_get_user_id", lambda req: owner.discord_id)

    assert (await theo.get_research(REQ, None))["result"] is None


async def test_history_reads_the_approval_written_to_the_result(monkeypatch, owner):
    session = RecordingSession()
    monkeypatch.setattr(theo, "get_session", lambda: session)
    monkeypatch.setattr(theo, "_get_user_id", lambda req: owner.discord_id)

    await theo.list_research(None)

    assert "result_json::jsonb->>'approved_by'" in session.statement_with("AS approved_by")


async def test_active_request_count_runs_under_the_account_lock(monkeypatch, owner):
    session = RecordingSession(
        {
            "FROM discord_users": [SimpleNamespace(is_unlimited=True, available=0)],
            "COUNT(*)": [(1,)],
        }
    )
    monkeypatch.setattr(theo, "get_client_ip", lambda req: "local")
    monkeypatch.setattr(theo._theo_limiter, "check", lambda ip: True)
    monkeypatch.setattr(theo, "get_session", lambda: session)
    with pytest.raises(HTTPException) as exc:
        await theo.submit_research(
            theo.ResearchSubmitRequest(question="What happened?"), None, owner
        )

    assert exc.value.status_code == 429
    lock, count = session.statements()
    assert "FOR UPDATE" in lock
    assert "COUNT(*)" in count
    assert session.commits == 0


@pytest.mark.parametrize("final", ["researched", "failed", "cancelled", "deferred"])
async def test_stream_after_full_progress_buffer_still_ends(monkeypatch, owner, final):
    async def no_wait(_):
        return None

    row = SimpleNamespace(user_id=owner.discord_id, status="running")
    session = RecordingSession({"SELECT user_id, status": [row], "SELECT status": [(final,)]})
    monkeypatch.setattr(theo, "asyncio", SimpleNamespace(sleep=no_wait))
    monkeypatch.setattr(theo, "get_session", lambda: session)
    monkeypatch.setattr(theo, "_get_user_id", lambda req: owner.discord_id)
    monkeypatch.setattr(theo_worker, "get_redis_client", lambda: None)
    monkeypatch.setattr(theo_worker, "_live_events", {REQ: []})
    response = await theo.stream_research(REQ, None)
    for i in range(theo_worker._MAX_EVENTS_PER_REQUEST):
        theo_worker._append_event(REQ, {"type": "progress", "n": i})
    stream = response.body_iterator
    for _ in range(theo_worker._MAX_EVENTS_PER_REQUEST):
        assert "event: progress" in await anext(stream)
    row.status = final
    theo_worker._append_event(REQ, {"type": "done", "status": final})

    tail = [event async for event in stream]

    assert len(theo_worker._live_events[REQ]) == theo_worker._MAX_EVENTS_PER_REQUEST
    assert len(tail) == 1
    assert "event: done" in tail[0]
    assert f'"status": "{final}"' in tail[0]


@pytest.mark.parametrize("report", ["Revised.\n\nOther.", "Same.\n\nSame."])
def test_editor_and_publish_agree_on_undecided_blocks(report):
    original = "Same.\n\nOther."
    first = theo_blocks.split_paper_into_blocks(original)[0]
    approvals = theo_blocks.upsert_decision(
        None, first.to_dict(), "approved", "reviewer", "2026-09-10"
    )
    blocks = theo_blocks.build_block_list_response(report, approvals, None)["blocks"]
    assembled = theo_blocks.compute_published_paper(report, None, approvals)

    assert [b["block_id"] for b in blocks if b["state"] == "pending"] == assembled[
        "pending_block_ids"
    ]
    assert blocks[0]["state"] == ("pending" if report.startswith("Revised.") else "approved")
    assert blocks[1]["state"] == "pending"
