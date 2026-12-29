"""Journal selection and source identities must survive malformed model output."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pipeline.lyra import article_generator as articles
from pipeline.lyra.article_checklist import ensure_youtube_sources
from pipeline.lyra.quality_gate import recompute_quality_passed
from pipeline.news_visibility import public_story_criteria


@pytest.mark.parametrize("name", ["hallucination_final", "high_contradictions"])
@pytest.mark.parametrize("bad_count", ["missing", None, False, 0.1, "invalid"])
def test_incomplete_measurement_cannot_clear_a_paper(name, bad_count):
    stored = {"hallucination_final": 0, "high_contradictions": 0}
    if bad_count == "missing":
        del stored[name]
    else:
        stored[name] = bad_count
    score = {"passed": True, "audit_gate_failures": stored}
    assert not recompute_quality_passed(score, {"passed": True}, undefined_title_terms=0)


def _item(video_id):
    return {
        "video_id": video_id,
        "video_title": "Roman road",
        "channel_name": "A channel",
        "facts": [f"A finding from {video_id}"],
        "headline": f"Excavating Roman roads {video_id}",
        "significance": 5,
    }


def test_missing_seconds_and_the_first_second_make_different_sources():
    item = _item("abcdefghijk")
    item["merged_sources"] = [
        {**_item("abcdefghijk"), "timestamp_seconds": 0},
        {**_item("abcdefghijk"), "timestamp_seconds": 102},
    ]
    facts = articles._build_youtube_facts(item)
    assert [fact["timestamp_seconds"] for fact in facts] == [None, 0, 102]
    assert [fact["url"] for fact in facts] == [
        "https://youtu.be/abcdefghijk",
        "https://youtu.be/abcdefghijk?t=0",
        "https://youtu.be/abcdefghijk?t=102",
    ]


def test_checklist_uses_the_same_first_second_as_the_journal():
    item = {**_item("abcdefghijk"), "timestamp_seconds": 0}
    _, sources = ensure_youtube_sources("Excavating Roman roads.", [], [item])
    assert sources[0]["url"] == "https://youtu.be/abcdefghijk?t=0"
    assert sources[0]["url"] == articles._build_youtube_facts(item)[0]["url"]


def test_withdrawn_stories_are_excluded_before_clustering():
    # A rejected item keeps its post and significance 1. It must not be used
    # as a corroborating source before the journal ranks the clusters.
    session = MagicMock()
    query = session.query.return_value.join.return_value.join.return_value
    query.filter.return_value.order_by.return_value.all.return_value = []
    articles._collect_article_items(
        *articles._get_completed_week_range(), session, articles.LyraSettings()
    )
    clauses = query.filter.call_args.args
    for required in public_story_criteria():
        assert any(required.compare(clause) for clause in clauses), str(required)


@pytest.mark.parametrize("cluster", [[0, 0], ["1", 1], [True, 0], [1.3, 0]])
def test_malformed_cluster_cannot_remove_an_unrelated_item(monkeypatch, cluster):
    items = [_item("abcdefghijk"), _item("abcdefghijl")]
    for item in items:
        item["timestamp_seconds"] = 20
    response = SimpleNamespace(text=json.dumps({"clusters": [cluster]}))
    monkeypatch.setattr(articles, "call_api", lambda **kwargs: response)
    selected = articles._cluster_related_items(items, articles.LyraSettings())
    assert len(selected) == 2
    assert all("merged_sources" not in item for item in selected)


def test_missing_snippet_does_not_turn_the_title_into_evidence():
    result = SimpleNamespace(
        prose="The excavation reached the road [1].",
        sources=[{"citation": 1, "url": "https://example.org", "label": "Roman road"}],
        video_sources=[],
    )
    _, sources, _ = articles._assemble_from_clusters([("excavation", "Excavations", result)])
    assert sources[0]["snippet"] == ""


def test_clustering_requires_a_response_object(monkeypatch, caplog):
    items = [_item("abcdefghijk"), _item("abcdefghijl")]
    monkeypatch.setattr(articles, "call_api", lambda **kwargs: SimpleNamespace(text="[]"))
    assert articles._cluster_related_items(items, articles.LyraSettings()) == items
    assert "cluster" in caplog.text.lower()


@pytest.mark.parametrize("payload", [{}, {"headline": "Week of October 5"}, {"tldr": "Summary"}])
def test_an_incomplete_headline_response_cannot_be_published(monkeypatch, payload):
    response = SimpleNamespace(text=json.dumps(payload))
    monkeypatch.setattr(articles, "call_api", lambda **kwargs: response)
    with pytest.raises(articles.LyraAPIError, match="headline"):
        articles._generate_headline_tldr("Body", articles.LyraSettings())
