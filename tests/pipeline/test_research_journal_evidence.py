"""The journal must retain source identity and missing evidence across stages."""

import json

import pytest

from pipeline.lyra import research_stages as stages
from pipeline.lyra import web_research as web
from pipeline.lyra.config import LyraSettings
from pipeline.lyra.theo_citations import CitationRegistry


@pytest.mark.parametrize("sources", [stages._build_source_list, stages._build_video_source_list])
def test_a_title_is_never_passed_off_as_evidence(sources):
    registry = CitationRegistry()
    web = registry.register_source("https://example.org/study", "Study", "")
    registry.assign_reference_number(web)
    registry.register_source("https://youtu.be/abcdefghijk", "Video", "")
    (source,) = sources(registry)
    assert source["label"]
    assert source["snippet"] == ""


@pytest.mark.parametrize("timestamp", [{}, {"timestamp_seconds": None}, {"timestamp_seconds": 0}])
def test_video_id_without_a_url_uses_only_the_supplied_timestamp(monkeypatch, timestamp):
    monkeypatch.setattr(stages, "_stage_search", lambda *_: "")
    monkeypatch.setattr(stages, "_stage_audit", lambda *a, **k: "")
    monkeypatch.setattr(stages, "_stage_specialists", lambda *_: {})
    result = stages.research_cluster(
        "q", [{"video_id": "abcdefghijk", **timestamp}], LyraSettings()
    )
    (source,) = result.video_sources
    suffix = "?t=0" if timestamp.get("timestamp_seconds") == 0 else ""
    assert source["url"] == "https://youtu.be/abcdefghijk" + suffix


@pytest.mark.parametrize("action", ["scored_sources", "rejected_sources"])
def test_a_single_source_audit_cannot_change_another_source(monkeypatch, action, caplog):
    registry = CitationRegistry()
    first = registry.register_source("https://example.org/a", "First", "A")
    second = registry.register_source("https://example.org/b", "Second", "B")
    original_tier = registry.get_reference(second).reliability_tier

    def audit(system, message, *args, **kwargs):
        if first in message:
            return json.dumps({action: [{"id": second, "reliability_tier": 1}]})
        return json.dumps({})

    monkeypatch.setattr(stages, "minimax_chat_anthropic", audit)
    stages._stage_audit("q", registry, LyraSettings())
    assert second in registry.sources
    assert registry.get_reference(second).reliability_tier == original_tier
    assert first in caplog.text


@pytest.mark.parametrize("identity", [{}, {"id": None}, {"id": ""}])
@pytest.mark.parametrize("action", ["scored_sources", "rejected_sources"])
def test_a_verdict_without_an_id_means_the_one_audited_source(monkeypatch, action, identity):
    registry = CitationRegistry()
    sid = registry.register_source("https://example.org/a", "First", "A")
    assert registry.get_reference(sid).reliability_tier != 2
    entry = {**identity, "reason": "Off-topic"}
    if action == "scored_sources":
        entry["reliability_tier"] = 2
    monkeypatch.setattr(
        stages, "minimax_chat_anthropic", lambda *a, **k: json.dumps({action: [entry]})
    )
    stages._stage_audit("q", registry, LyraSettings())
    if action == "rejected_sources":
        assert sid not in registry.sources
    else:
        assert registry.get_reference(sid).reliability_tier == 2


@pytest.mark.parametrize("case", ["boolean_tier", "both"])
def test_an_incomplete_or_conflicting_audit_is_not_a_verdict(monkeypatch, caplog, case):
    registry = CitationRegistry()
    sid = registry.register_source("https://example.org/a", "First", "A")
    original_tier = registry.get_reference(sid).reliability_tier
    score = {"id": sid, "reliability_tier": 1}
    reply = {"scored_sources": [score], "rejected_sources": []}
    if case == "boolean_tier":
        score["reliability_tier"] = True
    else:
        reply["rejected_sources"].append({"id": sid})
    monkeypatch.setattr(stages, "minimax_chat_anthropic", lambda *a, **k: json.dumps(reply))
    stages._stage_audit("q", registry, LyraSettings())
    assert sid in registry.sources
    assert registry.get_reference(sid).reliability_tier == original_tier
    assert sid in caplog.text


def test_contested_claims_keep_their_own_citations(monkeypatch):
    registry = CitationRegistry()
    source = registry.register_source("https://example.org/survey", "Survey", "Measured depth")
    synthesis = {"contested_claims": [{"claim": "Measured depth", "source_ids": [source]}]}
    prompts = []

    def write(system, message, *args, **kwargs):
        prompts.append(message)
        return "Measured depth [1]."

    monkeypatch.setattr(stages, "minimax_chat_anthropic", write)
    prose = stages._stage_write_section("q", synthesis, registry, LyraSettings())
    assert "CONTESTED: Measured depth [1]" in prompts[0]
    assert prose == "Measured depth [1]."
    assert registry.reference_numbers == {source: 1}


@pytest.mark.parametrize(
    ("reported", "actual"),
    [
        ("https://example.org/a", "https://example.org/another"),
        ("https://example.org/a", "https://reddit.com/?url=https://example.org/a"),
        ("https://www.reddit.com./a", "https://www.reddit.com./a"),
    ],
)
def test_web_citations_need_an_exact_unblocked_result(monkeypatch, reported, actual):
    verifier = object.__new__(web.MiniMaxWebResearch)
    reply = json.dumps([{"find": "A", "replace": "B", "source_url": reported}])
    monkeypatch.setattr(verifier, "_chat", lambda *args: reply)
    result = verifier._verify_section("A", [web.WebSearchResult("Other", actual, "quote")])
    assert result.web_citations == []
    assert result.corrected_text == "B"


def test_global_web_markers_cannot_be_remapped_as_local_markers(monkeypatch):
    verifier = object.__new__(web.MiniMaxWebResearch)
    refs = [web.WebSearchResult(label, f"https://example.org/{label}", label) for label in "ABC"]
    sections = [
        web.SectionVerification("A [w1]", refs[:1]),
        web.SectionVerification("## More\nB [w1] C [w2]", refs[1:]),
    ]
    monkeypatch.setattr(verifier, "_verify_one_section", lambda index, *args: sections[index])
    body, citations = verifier.verify_article("A\n\n## More\nB C")
    assert citations == refs
    assert body == "A [w1]\n\n## More\nB [w2] C [w3]"
