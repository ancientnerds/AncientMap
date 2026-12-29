"""A failed window must not look like a completed extraction with no places."""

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
        '{"mentions": ["a name"]}',
        '{"mentions": [{"name_as_written": "A story", "place_class": "site"}]}',
    ],
)
def test_unanswered_story_window_keeps_the_entire_slice_unread(monkeypatch, reply):
    _story_batch(monkeypatch)
    _model(monkeypatch, '{"mentions": []}', reply)
    with pytest.raises(RuntimeError, match="mentions"):
        prospector.run_stories(items=7, max_calls=2, dry_run=False)
    prospector.write.assert_not_called()
    prospector.mark_prospected.assert_not_called()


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
