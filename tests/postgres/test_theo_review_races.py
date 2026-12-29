# SPDX-License-Identifier: AGPL-3.0-only
"""Two review requests on one Theo draft. The first commit wins, the other gets 409."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from api.routes import theo
from api.services import theo_blocks
from pipeline import database

pytestmark = pytest.mark.integration
REQ = "11111111-2222-3333-4444-555555555555"
USER = SimpleNamespace(id=1, discord_id="owner", username="Reviewer")
FIRST = "A survey measured the third monolith in the Baalbek quarry in 2014 [1]."
SECOND = "Both blocks were cut from the bed that supplied the temple podium [2]."
REPORT = f"""# Trilithon

{FIRST}

{SECOND}

## References

[1] Baalbek quarry survey — https://a.example/survey (accessed 2026-09-01)
[2] Limestone beds of the Beqaa — https://a.example/beds (accessed 2026-09-01)
"""
VERSION = 3  # the title and both paragraphs were approved one by one


@pytest.fixture
def paper(pg_engine, monkeypatch):
    database.ResearchRequest.__table__.create(pg_engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    approvals = None
    for block in theo_blocks.split_paper_into_blocks(REPORT)[:VERSION]:
        approvals = theo_blocks.upsert_decision(approvals, block.to_dict(), "approved", "r", "now")
    with database.get_session() as session:
        session.add(
            database.ResearchRequest(
                id=uuid.UUID(REQ),
                user_id=USER.discord_id,
                question="Why?",
                effort="research",
                status="completed",
                is_public=False,
                result_json=json.dumps(
                    {
                        "report": REPORT,
                        "title": "Trilithon",
                        "quality_score": {"passed": True},
                        "section_approvals": approvals,
                    }
                ),
            )
        )

    async def researcher(user):
        return ["researcher"]

    monkeypatch.setattr(theo, "_require_fresh_researcher", researcher)
    monkeypatch.setattr(theo, "run_publish_side_effects", lambda **kwargs: {})
    monkeypatch.setattr("api.cardgame.achievements.check_achievements", lambda *args: None)
    return pg_engine


def stored(engine):
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT is_public, slug, result_json FROM research_requests WHERE id = :id"),
            {"id": REQ},
        ).one()
    return row.is_public, row.slug, json.loads(row.result_json)


def block_edit(old: str, new: str):
    block = next(b for b in theo_blocks.split_paper_into_blocks(REPORT) if old in b.content)
    return theo.patch_research_section(
        REQ,
        theo.SectionDecisionRequest(
            block_id=block.block_id, state="edited", expected_version=VERSION, content=new
        ),
        USER,
    )


REQUESTS = {
    "block edit": lambda: block_edit(SECOND, SECOND.replace("Both", "The two")),
    "full edit": lambda: theo.edit_research(
        REQ, theo.EditReportRequest(report=REPORT.replace("survey measured", "team measured")), USER
    ),
    "approve": lambda: theo.approve_research(REQ, USER),
    "publish": lambda: theo.publish_research(
        REQ,
        USER,
        dry_run=0,
        override=0,
        repair=0,
        expected_version=VERSION,
        x_theo_override_reason=None,
    ),
}


@pytest.mark.parametrize("late", REQUESTS)
@pytest.mark.parametrize("early", REQUESTS)
def test_the_later_write_never_replaces_the_earlier_one(paper, monkeypatch, early, late):
    read = theo._read_research_result
    interrupted = []

    def interleave(raw):
        # The late request has read the draft. The early one starts and commits now.
        if not interrupted:
            interrupted.append(raw)
            with ThreadPoolExecutor(1) as other:
                other.submit(asyncio.run, REQUESTS[early]()).result()
            interrupted.append(stored(paper))
        return read(raw)

    monkeypatch.setattr(theo, "_read_research_result", interleave)
    with pytest.raises(HTTPException) as lost:
        asyncio.run(REQUESTS[late]())

    assert lost.value.status_code == 409
    after_early = interrupted[1]
    assert after_early[2] != json.loads(interrupted[0])
    assert after_early[0] is (early == "publish")
    assert stored(paper) == after_early


def test_publication_rechecks_the_row_after_waiting_for_its_lock(paper):
    edited = REPORT.replace("survey measured", "team measured")
    with paper.connect() as editor:
        editor.execute(
            text("UPDATE research_requests SET result_json = :result WHERE id = :id"),
            {"id": REQ, "result": json.dumps({**stored(paper)[2], "report": edited})},
        )
        with ThreadPoolExecutor(1) as other:
            publication = other.submit(asyncio.run, REQUESTS["publish"]())
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                with paper.connect() as observer:
                    waiting = observer.exec_driver_sql(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
                    ).scalar_one()
                if waiting:
                    break
                time.sleep(0.02)
            assert waiting == 1 and not publication.done()
            editor.commit()
            with pytest.raises(HTTPException) as lost:
                publication.result(timeout=10)

    assert lost.value.status_code == 409
    is_public, slug, result = stored(paper)
    assert (is_public, slug, result["report"]) == (False, None, edited)


@pytest.mark.parametrize("name", REQUESTS)
def test_each_request_alone_commits_its_draft(paper, name):
    before = stored(paper)
    asyncio.run(REQUESTS[name]())

    is_public, slug, result = stored(paper)
    assert result != before[2]
    assert (is_public, slug) == ((True, "trilithon") if name == "publish" else (False, None))
