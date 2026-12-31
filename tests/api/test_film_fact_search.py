# SPDX-License-Identifier: AGPL-3.0-only
"""The checked facts of our films in the search: index, Lyra and Theo.

The index only finds. What a hit says comes from the database, the source is always the original
work, and a film that is not public yet is not named. DB-less: Qdrant, Voyage and BM25 are
stand-ins.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from api.services import film_fact_index, lyra_agent, lyra_embeddings, lyra_tools
from pipeline.lyra import theo_sources
from pipeline.lyra.film_knowledge import Site, StandingFact
from tests.api.test_lyra_vector_search_scope import _ctx, _Embeddings, _Reranker, _Sparse
from tests.film_delivery import BOOK, FILM, SCAN, SITE_ID, SOURCE, TITLE

HILL = Site(SITE_ID, "Sample Hill", "Norway")
WORDS = "then set the tin lamp on the shelf"


def _fact(fact_id="c1", film=FILM, **changes) -> StandingFact:
    values = {
        "film": film,
        "fact_id": fact_id,
        "statement": f"In 1911 the guides lit the room with a lamp ({fact_id}).",
        "contested": False,
        "quotes": [WORDS],
        "source": SOURCE,
        "urls": [BOOK],
        "as_of": "",
        "site": HILL,
        "site_type": "Temple complex",
        "period_name": "1500 - 500 BC",
        "public_title": None,
        "video_id": None,
    }
    return StandingFact(**{**values, **changes})


class _Index:
    """Qdrant with one collection, as far as sync, counts and the search use it."""

    def __init__(self, points=()):
        self.points = {str(p.id): p for p in points}
        self.names = {"film_facts"}
        self.log: list[str] = []

    def get_collections(self):
        return SimpleNamespace(collections=[SimpleNamespace(name=n) for n in self.names])

    def create_collection(self, collection_name, **_kwargs):
        self.names.add(collection_name)

    def scroll(self, scroll_filter=None, **_kwargs):
        self.log.append("scroll")
        wanted = scroll_filter.must[0].match.value if scroll_filter else None
        return [p for p in self.points.values() if wanted in (None, p.payload["film"])], None

    def delete(self, points_selector, **_kwargs):
        for key in points_selector.points:
            del self.points[key]

    def upsert(self, points, **_kwargs):
        self.points |= {str(p.id): p for p in points}

    def count(self, _name, count_filter, exact):
        wanted = count_filter.must[0].match.value
        return SimpleNamespace(count=sum(p.payload["film"] == wanted for p in self.points.values()))

    def query_points(self, **_kwargs):
        return SimpleNamespace(points=list(self.points.values()))


@pytest.fixture
def world(monkeypatch):
    """The database (`facts`) and the index beside it."""
    state = SimpleNamespace(facts=[], index=_Index(), embedded=[], reranker=_Reranker())

    def standing(_session, _now, *, keys=None):
        state.index.log.append("database")
        return [f for f in state.facts if keys is None or (f.film, f.fact_id) in keys]

    def embed(texts):
        state.embedded += texts
        return [[0.1] * 3 for _ in texts]

    embeddings = _Embeddings()
    embeddings.embed_documents = embed
    monkeypatch.setattr(film_fact_index, "standing_facts", standing)
    monkeypatch.setattr(film_fact_index, "get_session", lambda: _ctx(None))
    monkeypatch.setattr(lyra_embeddings, "get_qdrant_client", lambda: state.index)
    monkeypatch.setattr(lyra_embeddings, "get_embeddings", lambda usage="query": embeddings)
    monkeypatch.setattr(lyra_embeddings, "get_sparse_model", _Sparse)
    monkeypatch.setattr(lyra_embeddings, "get_reranker", lambda: state.reranker)
    return state


def test_the_index_follows_the_database_and_embeds_only_what_changed(world):
    world.index.names.clear()
    world.facts = [_fact("c1"), _fact("c2"), _fact("k1", film="other-film")]
    assert film_fact_index.sync() == {"stands": 3, "written": 3, "deleted": 0}
    assert world.embedded[0].startswith("Sample Hill, Norway | In 1911")
    assert film_fact_index.sync() == {"stands": 3, "written": 0, "deleted": 0}
    world.facts = [_fact("c1", statement="Another sentence about the lamp."), world.facts[2]]
    assert film_fact_index.sync(FILM) == {"stands": 1, "written": 1, "deleted": 1}
    assert film_fact_index.counts([FILM, "other-film"]) == {FILM: 1, "other-film": 1}


def test_the_index_is_read_before_the_database(world):
    """A delivery that commits in between must not look like a leftover."""
    world.facts = [_fact()]
    film_fact_index.sync()
    assert world.index.log == ["scroll", "database"]


def test_an_index_that_cannot_be_asked_has_no_number(world, monkeypatch):
    world.index.names.clear()
    assert film_fact_index.counts(["a"]) == {"a": 0}
    monkeypatch.setattr(lyra_embeddings, "get_qdrant_client", Mock(side_effect=ConnectionError))
    assert film_fact_index.counts(["a"]) is None


def test_a_hit_says_what_the_database_says_now(world):
    world.facts = [_fact("c1"), _fact("c2")]
    film_fact_index.sync()
    world.facts = [_fact("c1", contested=True)]  # c2 was withdrawn since the index was written
    (hit,) = json.loads(lyra_tools.vector_search.invoke({"query": "x", "collection": "film_facts"}))
    assert hit["name"] == "Sample Hill" and hit["contested"] is True
    assert hit["source_urls"] == [BOOK] and hit["source"] == SOURCE
    assert len(world.reranker.docs) == 1 and "lamp" in world.reranker.docs[0]


def test_an_unpublished_film_never_leaves_the_search(world):
    world.facts = [_fact("c1")]
    film_fact_index.sync()
    answer = lyra_tools.vector_search.invoke({"query": "x", "collection": "film_facts"})
    assert FILM not in answer and "our_film" not in answer
    # The point's own id can be guessed back to the film's name, so nobody outside gets it.
    assert film_fact_index.point_id(FILM, "c1") not in answer
    world.facts = [_fact("c1", public_title=TITLE, video_id="abcdefghijk")]
    answer = lyra_tools.vector_search.invoke({"query": "x", "collection": "film_facts"})
    assert json.loads(answer)[0]["our_film"] == {
        "title": TITLE,
        "channel": "Ancient Nerds",
        "video_id": "abcdefghijk",
    }


def _item(fact_id, relevance, **changes):
    fact = _fact(fact_id, **changes)
    return {**film_fact_index._result(fact), "id": fact_id, "relevance": relevance}


def _retrieve(monkeypatch, *facts, sites=(), context_type="global"):
    """One list of facts for each variant of the question."""
    asked = []

    def search(query, collection, limit):
        asked.append(collection)
        hits = {"film_facts": facts[int(query)] if facts else [], "sites": list(sites)}
        return hits.get(collection, []), 0

    monkeypatch.setattr(lyra_agent, "_hybrid_search", search)
    queries = [str(n) for n in range(len(facts) or 1)]
    context, *_, kept = lyra_agent._auto_retrieve(queries, context_type)
    return context, asked, kept


def test_lyra_gets_facts_about_the_sites_of_the_question_with_their_source(monkeypatch):
    site = {"id": HILL.id, "name": HILL.name, "relevance": 0.9}
    low = lyra_tools.FILM_FACT_MIN_RELEVANCE / 2
    context, _, _ = _retrieve(monkeypatch, [_item("c1", low, contested=True)], sites=[site])
    assert "### Checked facts" in context
    assert f"Source: {SOURCE}, {BOOK}" in context
    assert "sources disagree" in context and "Our film" not in context


def test_lyra_gets_no_fact_about_another_place_unless_it_is_about_the_question(monkeypatch):
    site = {"id": "another", "name": "Angkor", "relevance": 0.9}
    low = lyra_tools.FILM_FACT_MIN_RELEVANCE - 0.01
    assert "Checked facts" not in _retrieve(monkeypatch, [_item("c1", low)], sites=[site])[0]
    high = lyra_tools.FILM_FACT_MIN_RELEVANCE
    assert "Checked facts" in _retrieve(monkeypatch, [_item("c1", high)], sites=[site])[0]
    assert "film_facts" not in _retrieve(monkeypatch, context_type="news")[1]


def test_the_best_score_of_the_variants_counts_and_a_chat_gets_few_facts(monkeypatch):
    low = lyra_tools.FILM_FACT_MIN_RELEVANCE - 0.01
    _, _, kept = _retrieve(monkeypatch, [_item("c1", 0.9)], [_item("c1", low)], [_item("c1", low)])
    assert [(fact["id"], fact["relevance"]) for fact in kept] == [("c1", 0.9)]
    variants = [[_item(f"{v}{n}", 0.6 + n / 100) for n in range(4)] for v in "abc"]
    _, _, kept = _retrieve(monkeypatch, *variants)
    assert len(kept) == lyra_agent._FACTS_PER_CHAT
    assert [fact["relevance"] for fact in kept] == [0.63, 0.63, 0.63, 0.62, 0.62]


def _answer_data(facts, tool_items):
    raw = f"[vector_search] {json.dumps(tool_items, ensure_ascii=False)}"
    payloads = [("vector_search", tool_items)]
    catalogue = json.loads(
        lyra_agent._build_entities_catalogue([], [], [], [], facts, payloads, [raw])
    )
    return catalogue, raw


def test_the_answer_can_name_and_link_the_source_after_a_tool_search():
    """The answer is written in two passes, and the second may copy addresses from here only."""
    other = _item("c2", 0.8, source="Another book", urls=[SCAN], quotes=[])
    catalogue, raw = _answer_data([_item("c1", 0.9)], [_item("c1", 0.9), other])
    assert catalogue["links"] == [
        {"text": SOURCE, "url": BOOK},
        {"text": "Another book", "url": SCAN},
    ]
    assert catalogue["videos"] == []
    prose = lyra_agent._build_synthesis_messages("Which lamp?", [raw], "", "")[-1].content
    assert f"## Retrieved Sources (2 found)\n1. {SOURCE}\n2. Another book\n" in prose


def test_our_public_film_is_a_video_that_the_answer_may_show(monkeypatch):
    public = _item("c1", 0.9, public_title=TITLE, video_id="abcdefghijk")
    catalogue, raw = _answer_data([], [public])
    assert catalogue["videos"] == [
        {
            "video_id": "abcdefghijk",
            "channel": "Ancient Nerds",
            "timestamp_seconds": 0,
            "headline": TITLE,
        }
    ]
    context, _, _ = _retrieve(monkeypatch, [public])
    assert f"Our film about it: {TITLE} (Ancient Nerds) [youtube: abcdefghijk]" in context
    for found in (
        lyra_agent._retrieved_video_ids(context, [], [], []),
        lyra_agent._retrieved_video_ids("", [], [], [raw]),
    ):
        assert found == {"abcdefghijk"}


@pytest.mark.asyncio
async def test_theo_gets_the_work_and_its_own_words_and_never_our_statement(monkeypatch):
    items = [
        _item("c1", 0.9),
        _item("c2", 0.8, quotes=["a hook of wire"]),
        _item("c3", 0.8, quotes=[], urls=["https://example.org/no-words"]),
        _item("c4", 0.7, quotes=["w " * 400], urls=["https://example.org/long"]),
        _item("c5", lyra_tools.FILM_FACT_MIN_RELEVANCE - 0.01, urls=["https://example.org/far"]),
        # Two works, and nobody can say whose words are whose.
        _item("c6", 0.7, quotes=["one", "two"], urls=["https://example.org/a", SCAN]),
        # A copy in a web archive is no second work.
        _item("c7", 0.6, urls=[BOOK, f"https://web.archive.org/web/2020/{BOOK}"]),
    ]
    monkeypatch.setattr(lyra_tools, "_hybrid_search", lambda *a, **k: (items, 0))
    book, long = await theo_sources.FilmFactsAdapter().search("lamp")
    assert (book.url, book.self_source) == (BOOK, False)
    # The address is the whole book, so its name carries no page of one row.
    assert (book.title, SOURCE) == (
        "J. Doe, A Walk to Sample Hill",
        f"{book.title}, chapter IV, p. 57",
    )
    assert book.snippet == f"{WORDS} … a hook of wire"
    assert "In 1911" not in book.snippet + long.snippet
    # Longer words would count as the fetched page, and Theo would never read the page itself.
    from pipeline.lyra.handlers.content_fetch import _ALREADY_FETCHED_THRESHOLD

    assert len(long.snippet) < _ALREADY_FETCHED_THRESHOLD


class _Answers(theo_sources.SourceAdapter):
    default_tier = 1

    def __init__(self, name, answers):
        self._name, self._answers = name, answers

    @property
    def name(self):
        return self._name

    async def search(self, query, max_results=10):
        return self._answers.get(query, [])


@pytest.mark.asyncio
async def test_a_films_result_never_hides_a_catalogues_richer_one(monkeypatch):
    def film(words):
        return theo_sources.RawSource(BOOK, SOURCE, words, source_api="film_facts", default_tier=3)

    paper = theo_sources.RawSource(
        f"{BOOK}/", "A Walk", "An abstract.", doi="10.1/x", source_api="openalex", default_tier=1
    )
    search = theo_sources.MultiSourceSearch.__new__(theo_sources.MultiSourceSearch)
    search._adapters = {
        "film_facts": _Answers("film_facts", {"one": [film("lamp")], "two": [film("hook")]}),
        "openalex": _Answers("openalex", {"two": [paper]}),
    }
    (both,) = await search.search(["one"], "standard") + []
    assert both.snippet == "lamp"
    (best,) = await search.search(["one", "two"], "standard")
    assert (best.doi, best.snippet) == ("10.1/x", "An abstract.")
    (joined,) = await search.search(["one", "two"], "standard", ["openalex"])
    assert joined.snippet == "lamp … hook"


@pytest.mark.asyncio
async def test_a_failed_search_costs_theo_one_adapter_and_not_the_run(monkeypatch):
    broken = Mock(side_effect=lyra_tools.HybridSearchUnavailableError("down"))
    monkeypatch.setattr(lyra_tools, "_hybrid_search", broken)
    assert await theo_sources.FilmFactsAdapter().search("lamp") == []
