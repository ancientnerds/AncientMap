# SPDX-License-Identifier: AGPL-3.0-only
"""The chat names only stories with a public page (pipeline/news_visibility.py), on private PostgreSQL."""

import json
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.services import lyra_agent, lyra_embeddings, lyra_prompts, lyra_tools
from pipeline import database
from tests.api.test_lyra_vector_search_scope import _Embeddings, _Qdrant, _Reranker, _Sparse
from tests.postgres.test_api_jobs import _insert_site
from tests.postgres.test_api_jobs import site_db as site_db

pytestmark = pytest.mark.integration

# headline -> post_text, significance, video. The unwritten story shares the video of a public
# one and outranks it: a query that picks the best story per video first would lose both.
STORIES = {
    "Public find": ("Post", 2, "video-one"),
    "Unwritten story": (None, 9, "video-one"),
    "Withdrawn story": ("Post", 1, "video-two"),
    "Unscored story": ("Post", None, "video-three"),
}


@pytest.fixture
def site(site_db, pg_engine, monkeypatch):
    database.Base.metadata.create_all(
        pg_engine,
        tables=[m.__table__ for m in (database.NewsChannel, database.NewsVideo, database.NewsItem)],
    )
    site_db.execute(text("CREATE EXTENSION unaccent"))
    site = _insert_site(site_db, "Gate")
    site_db.execute(text("UPDATE unified_sites SET country = 'Italy'"))
    site_db.add(database.NewsChannel(id="channel", name="Ancient Architects"))
    site_db.flush()
    for video in sorted({video for _, _, video in STORIES.values()}):
        site_db.add(database.NewsVideo(id=video, channel_id="channel", title=video))
    site_db.flush()
    for number, (headline, (post, significance, video)) in enumerate(STORIES.items(), 1):
        site_db.add(
            database.NewsItem(
                id=number,
                video_id=video,
                headline=headline,
                summary="Excavation of the gate",
                post_text=post,
                significance=significance,
                site_id=UUID(site),
                site_name_extracted="Gate",
            )
        )
    site_db.commit()
    for module in (lyra_tools, lyra_agent, lyra_prompts):
        monkeypatch.setattr(module, "get_session", lambda: Session(pg_engine))
    return site


@pytest.mark.parametrize("search", [{}, {"query": "excavations"}, {"channel": "Architects"}])
def test_the_news_search_finds_only_public_stories(site, search):
    found = json.loads(lyra_tools.search_news.invoke(search))
    assert [item["headline"] for item in found] == ["Public find"]


@pytest.mark.parametrize(
    "filters",
    [
        {"site_ids": True},
        {"site_names": ["Gate"]},
        {"country": "Italy"},
        {"channel": "Architects"},
        {"min_significance": 1},
    ],
)
def test_the_news_of_a_site_or_filter_are_only_public_stories(site, filters):
    if "site_ids" in filters:
        filters = {"site_ids": [site]}
    found = lyra_agent._get_related_news(**filters)
    assert [item["headline"] for item in found] == ["Public find"]


def test_the_open_story_is_context_only_with_a_public_page(site):
    # /lyra.html?news=<id> sends the number of any story, and a typed or old link names a hidden one.
    context = {
        headline: lyra_prompts._build_context_prompt("news", str(number), None)
        for number, headline in enumerate(STORIES, 1)
    }
    assert "- Headline: Public find\n" in context.pop("Public find")
    assert set(context.values()) == {""}


def test_the_semantic_search_drops_stories_that_are_not_public(site, monkeypatch):
    # The index holds every story with the significance of the day it was indexed.
    points = [
        SimpleNamespace(id=f"p{number}", payload={"id": number, "headline": h, "significance": 9})
        for number, h in enumerate([*STORIES, "Deleted story"], 1)
    ]
    monkeypatch.setattr(lyra_embeddings, "get_qdrant_client", lambda: _Qdrant(points))
    monkeypatch.setattr(lyra_embeddings, "get_embeddings", lambda usage: _Embeddings())
    monkeypatch.setattr(lyra_embeddings, "get_sparse_model", _Sparse)
    monkeypatch.setattr(lyra_embeddings, "get_reranker", _Reranker)
    found = json.loads(lyra_tools.vector_search.invoke({"query": "gate", "collection": "news"}))
    assert [item["headline"] for item in found] == ["Public find"]
    context, _, cards, *_ = lyra_agent._auto_retrieve(["gate"], "news")
    assert [card["headline"] for card in cards] == ["Public find"]
    assert not [h for h in [*STORIES, "Deleted story"][1:] if h in context]
