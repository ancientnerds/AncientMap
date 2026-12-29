"""A failed window must not look like a completed extraction with no places."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline.lyra import config, minimax_shared, prospector
from pipeline.lyra.prospector.corpus import PaperUnit, StoryUnit
from pipeline.lyra.prospector.extract_papers import Budget, extract_paper


def _model(monkeypatch, *texts):
    replies = [
        SimpleNamespace(
            content=[SimpleNamespace(text=text)],
            usage={"input_tokens": 25, "output_tokens": 10},
            stop_reason="end_turn",
        )
        for text in texts
    ]
    monkeypatch.setattr(config, "call_api", Mock(side_effect=replies))
    monkeypatch.setattr(minimax_shared, "minimax_chat_anthropic", lambda *a, **k: pytest.fail())


def _story_batch(monkeypatch):
    units = [StoryUnit(i, "video", None, "A story.") for i in range(7)]
    monkeypatch.setattr(prospector, "check_quota", lambda: None)
    monkeypatch.setattr(prospector, "get_session", nullcontext)
    monkeypatch.setattr(prospector, "load_stories", lambda *a, **k: units)
    monkeypatch.setattr(prospector, "prepare", Mock())
    monkeypatch.setattr(prospector, "write", Mock(return_value={}))
    monkeypatch.setattr(prospector, "mark_prospected", Mock())


@pytest.mark.parametrize(
    "reply",
    [
        "{}",
        '{"mentions": null}',
        '{"mentions": "none"}',
    ],
)
def test_unanswered_story_window_keeps_the_entire_slice_unread(monkeypatch, reply):
    _story_batch(monkeypatch)
    _model(monkeypatch, '{"mentions": []}', reply)
    with pytest.raises(RuntimeError, match="mentions"):
        prospector.run_stories(items=7, max_calls=2, dry_run=False)
    prospector.write.assert_not_called()
    prospector.mark_prospected.assert_not_called()


@pytest.mark.parametrize("country", [{}, {"country_as_written": None}, {"country_as_written": []}])
def test_a_place_without_a_country_phrase_keeps_its_window(monkeypatch, country):
    place = {"name_as_written": "Ur", "place_class": "site", "period_as_written": "2100 BC"}
    other = {"name_as_written": "Uruk", "place_class": "site", "country_as_written": "Iraq"}
    _model(monkeypatch, json.dumps({"mentions": [{**place, **country}, other]}))
    unit = PaperUnit("paper", "sample", "Ur flourished in 2100 BC in Iraq.\n\nUruk lies in Iraq.")
    found = extract_paper(unit, budget=Budget(5000, 1), temperature=0.1)
    assert [(m.name, m.country_in_text, m.period_phrase) for m in found.mentions] == [
        ("Ur", None, "2100 BC"),
        ("Uruk", "Iraq", None),
    ]
    assert (found.stats.emitted, found.stats.rejected) == (2, 0)


@pytest.mark.parametrize(
    "entry",
    ["Ur", None, {"place_class": "site"}, {"name_as_written": "Ur"}, {"name_as_written": 7}],
)
def test_an_unusable_entry_is_counted_not_dropped(monkeypatch, entry):
    names = [f"Tell {letter}" for letter in "ABCDEFG"]
    places = [{"name_as_written": n, "place_class": "site"} for n in names]
    text = ", ".join(names) + " and Ur."
    _model(monkeypatch, json.dumps({"mentions": [entry, *places]}))
    found = extract_paper(
        PaperUnit("paper", "sample", text), budget=Budget(5000, 1), temperature=0.1
    )
    assert [m.name for m in found.mentions] == names
    assert (found.stats.emitted, found.stats.rejected) == (8, 1)

    # The grounding alarm sees the entry too: one of two is above its limit.
    _model(monkeypatch, json.dumps({"mentions": [entry, places[0]]}))
    with pytest.raises(RuntimeError, match="reject rate"):
        extract_paper(PaperUnit("paper", "s", text), budget=Budget(5000, 1), temperature=0.1)


def test_explicit_empty_lists_still_mark_stories_read(monkeypatch):
    _story_batch(monkeypatch)
    _model(monkeypatch, '{"mentions": []}', '{"mentions": []}')
    result = prospector.run_stories(items=7, max_calls=2, dry_run=False)
    assert result == {"items": 7, "calls": 2, "tokens": 70}
    prospector.mark_prospected.assert_called_once_with(None, list(range(7)))


def test_paper_with_a_missing_window_is_not_returned_as_complete(monkeypatch):
    _model(
        monkeypatch,
        '{"mentions": [{"name_as_written": "Uruk", "place_class": "site", '
        '"country_as_written": "", "period_as_written": ""}]}',
        "{}",
    )
    unit = PaperUnit("paper", "sample", "Uruk. " + "x " * 3900 + "\n\n" + "y " * 200)
    budget = Budget(max_tokens=5000, max_calls=2)
    with pytest.raises(RuntimeError, match="mentions"):
        extract_paper(unit, budget=budget, temperature=0.1)
    assert budget.calls == 2
