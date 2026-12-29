"""A high score still needs the complete judge response and citation audit."""

import json
from unittest.mock import Mock

import pytest

from pipeline.lyra.theo_quality_judge import PROMPTS_DIR, judge_paper

AUDIT = {"uncited_paragraphs": 0, "orphaned_refs": [], "invalid_markers": []}
DIMENSIONS = {
    "attribution_accuracy": 10,
    "source_fidelity": 10,
    "hedging": 10,
    "coherence": 10,
    "question_fidelity": 10,
}


def _judge(reply, audit=AUDIT):
    chat = Mock(return_value=json.dumps(reply))
    return judge_paper("Claim [1]", "Question?", audit, [], chat, "mock")


@pytest.mark.parametrize(
    "reply",
    [
        {"dimensions": DIMENSIONS},
        {"dimensions": DIMENSIONS, "problems": [{}]},
        {"dimensions": DIMENSIONS, "problems": None},
        {"dimensions": DIMENSIONS, "problems": ["unknown"]},
        {"dimensions": DIMENSIONS, "problems": [{"type": "source_gap", "stage": []}]},
        {"dimensions": DIMENSIONS, "problems": [{"type": "source_gap", "claim": 42}]},
        {"dimensions": {**DIMENSIONS, "source_fidelity": "10"}, "problems": []},
        {"dimensions": {**DIMENSIONS, "source_fidelity": True}, "problems": []},
        {
            "dimensions": {k: v for k, v in DIMENSIONS.items() if k != "source_fidelity"},
            "problems": [],
        },
        None,
    ],
)
def test_incomplete_judgment_cannot_pass(reply, caplog):
    result = _judge(reply)
    assert not result["passed"]
    assert result["badge"] == "Unverified"
    assert "Quality judge" in caplog.text


def test_a_complete_judgment_with_no_problems_can_pass():
    result = _judge({"dimensions": DIMENSIONS, "problems": []})
    assert result["score"] == 100
    assert result["passed"]


@pytest.mark.parametrize("index", [1, 2])
def test_prompt_examples_agree_with_the_weighted_mechanical_scores(index):
    prompt = (PROMPTS_DIR / "theo_quality_judge.txt").read_text(encoding="utf-8")
    example = json.loads(prompt.split("```json")[index].split("```", 1)[0])
    audit = {**AUDIT, "uncited_paragraphs": 1, "orphaned_refs": [6]}
    result = _judge(example, audit)
    assert result["dimensions"]["citation_coverage"] == 18
    assert result["dimensions"]["reference_integrity"] == 9
    assert result["score"] == example["score"]
    assert result["dimensions"] == example["dimensions"]
    assert result["passed"] == example["passed"]


def test_a_complete_judgment_cannot_overrule_a_known_failure():
    problems = [{"type": "source_fidelity_failure", "action": "strip_claim", "claim": "Claim"}]
    result = _judge({"dimensions": DIMENSIONS, "problems": problems})
    assert result["score"] == 100
    assert not result["passed"]
    assert result["problems"] == problems


def test_a_partial_judgment_keeps_known_failures_available_for_removal():
    problems = [{"type": "attribution_failure", "action": "strip_claim", "claim": "Claim"}]
    result = _judge({"dimensions": {"coherence": 9}, "problems": problems})
    assert not result["passed"]
    assert result["problems"] == problems


@pytest.mark.parametrize("key", AUDIT)
def test_missing_audit_data_does_not_award_full_points(key):
    with pytest.raises(KeyError, match=key):
        _judge(
            {"dimensions": DIMENSIONS, "problems": []}, {k: v for k, v in AUDIT.items() if k != key}
        )
