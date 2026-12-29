# SPDX-License-Identifier: AGPL-3.0-only
"""Only reviewed content belongs in the public research library."""

from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api import cache
from api.routes import theo
from api.services import theo_blocks
from tests.fake_sql import OrmSession, RecordingSession

REQ = "11111111-2222-3333-4444-555555555555"


async def test_search_failure_is_not_an_empty_duplicate_list(monkeypatch):
    def offline(*args, **kwargs):
        raise RuntimeError("index unavailable")

    monkeypatch.setattr(theo, "get_client_ip", lambda req: "local")
    monkeypatch.setattr(theo._theo_limiter, "check", lambda ip: True)
    monkeypatch.setattr("pipeline.lyra.theo_research_index.search_similar", offline)
    with pytest.raises(HTTPException) as exc:
        await theo.check_duplicates(theo.DuplicateCheckRequest(question="What happened?"), None)
    assert exc.value.status_code == 503


async def test_public_paper_does_not_expose_the_edit_history(monkeypatch):
    # upsert_decision retains entries from earlier revisions for debugging.
    approvals = theo_blocks.upsert_decision(
        None,
        theo_blocks.split_paper_into_blocks("Withdrawn text")[0].to_dict(),
        "edited",
        "reviewer",
        "2026-09-10",
        "Withdrawn text",
    )
    stored = {
        "report": "Final edit",
        "published_report": "Final edit",
        "section_approvals": approvals,
    }
    row = SimpleNamespace(
        id=REQ,
        question="Why?",
        slug="why",
        published_by="author",
        published_at=None,
        result_json=json.dumps(stored),
        sites_found=3,
        tools_used=1,
        duration_ms=10,
    )
    session = RecordingSession({"FROM research_requests": [row]})
    monkeypatch.setattr(theo, "get_session", lambda: session)

    paper = await theo.get_public_research("why")

    assert "Withdrawn text" not in json.dumps(paper)
    assert "section_approvals" not in paper["result"]
    assert paper["result"]["report"] == "Final edit"
    assert "section_approvals" in stored


async def test_library_cards_read_the_published_hero_before_the_draft(monkeypatch):
    session = RecordingSession({"SELECT COUNT(*)": [(0,)]})
    monkeypatch.setattr(theo, "get_session", lambda: session)

    await theo.list_public_research(offset=0, limit=20)

    sql = session.statement_with("AS hero_src")
    # JSON null is a rejected hero. Only an absent key may use the legacy image.
    assert "published_hero_image" in sql
    assert (
        "COALESCE(r.result_json::jsonb->'published_hero_image', r.result_json::jsonb->'hero_image')->>'src'"
        in sql
    )


async def test_public_audio_requires_a_completed_public_paper(monkeypatch):
    session = OrmSession([[]])
    monkeypatch.setattr(theo, "get_session", lambda: nullcontext(session))

    with pytest.raises(HTTPException) as exc:
        await theo.get_tts_status_public("why")

    assert exc.value.status_code == 404
    assert "research_requests.is_public" in session.sql[0]
    assert "research_requests.status = 'completed'" in session.sql[0]


@pytest.mark.parametrize("action", ["unpublish", "delete"])
async def test_withdrawing_a_paper_invalidates_public_reads(monkeypatch, tmp_path, action):
    row = SimpleNamespace(user_id="owner", status="completed", is_public=True, slug="why")
    session = RecordingSession({"FROM research_requests WHERE id": [row]})
    monkeypatch.setattr(theo, "get_session", lambda: session)
    monkeypatch.setattr(theo, "_get_user_id", lambda req: "owner")
    monkeypatch.setattr(theo, "__file__", str(tmp_path / "api" / "routes" / "theo.py"))
    monkeypatch.setattr(theo, "indexnow_submit", lambda urls: None)
    monkeypatch.setattr("pipeline.lyra.theo_research_index.delete_paper", lambda paper_id: 1)
    monkeypatch.setattr(cache, "get_redis_client", lambda: None)
    monkeypatch.setattr(cache, "_memory_cache", {})
    keys = ("pubv1:research:paper:why", "pubv1:research:1:20:_", "theo:current")
    for key in keys:
        cache.cache_set(key, {"title": "Withdrawn"})

    async def fresh_roles(user):
        return ["researcher"]

    monkeypatch.setattr(theo, "_require_fresh_researcher", fresh_roles)
    if action == "unpublish":
        await theo.unpublish_research(REQ, SimpleNamespace(discord_id="owner"))
    else:
        await theo.delete_research(REQ, None)

    assert session.commits == 1
    assert all(cache.cache_get(key) is None for key in keys)
