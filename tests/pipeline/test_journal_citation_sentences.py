"""A citation the assessor adds stays with its sentence in every later step of the journal."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

from pipeline.lyra import journal_assessor
from pipeline.lyra.citation_verifier import _sentences_by_citation
from pipeline.lyra.config import LyraSettings

SOURCES = [
    {"citation": 1, "label": "Wall report", "url": "https://example.org/1"},
    {"citation": 2, "label": "Gate report", "url": "https://example.org/2"},
]
SENTENCES = [f"The {part} was measured again in the summer." for part in ("wall", "gate", "road")]


def _answer(monkeypatch, payload):
    call = Mock(return_value=SimpleNamespace(text=json.dumps(payload)))
    monkeypatch.setattr(journal_assessor, "call_api", call)
    return call


def _cited(monkeypatch):
    """The paragraph as the assessor's coverage step (D2) leaves it."""
    paragraph = " ".join(SENTENCES)
    matches = [
        {"sentence_index": index, "source_number": index + 1, "confidence": "high"}
        for index in (0, 1)
    ]
    _answer(monkeypatch, {"sentence_citations": matches})
    return journal_assessor._fix_d2_citation_coverage(
        paragraph, SOURCES, [paragraph], LyraSettings()
    )


def test_trimming_a_section_moves_no_citation_to_another_sentence(monkeypatch):
    paragraph = _cited(monkeypatch)
    monkeypatch.setattr(journal_assessor, "_section_word_limit", lambda header: 20)
    call = _answer(monkeypatch, {"keep_indices": [1]})
    body = f"## Excavations\n\n{paragraph}\n"
    trimmed = journal_assessor._fix_d10_section_balance(body, SOURCES, LyraSettings())
    assert f"[1] {SENTENCES[1]} [2]" in call.call_args.kwargs["messages"][0]["content"]
    assert trimmed == f"## Excavations\n\n{SENTENCES[1]} [2]\n"


def test_each_citation_is_checked_against_its_own_sentence(monkeypatch):
    # The re-verification after the assessor asks the model about exactly this sentence.
    grouped = _sentences_by_citation(_cited(monkeypatch))
    assert grouped == {1: [f"{SENTENCES[0]} [1]"], 2: [f"{SENTENCES[1]} [2]"]}


def test_a_citation_at_the_end_of_a_paragraph_is_checked_with_a_claim():
    assert _sentences_by_citation(f"{SENTENCES[0]} [1]\n\n{SENTENCES[1]} [2]") == {
        1: [f"{SENTENCES[0]} [1]"],
        2: [f"{SENTENCES[1]} [2]"],
    }
