"""A journal marker needs source text and an explicit verification verdict."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from pipeline.lyra import citation_verifier as verifier

BODY = "The quarry was measured in 2014 [1]."
REFERENCES = "\n\n## References\n\n[1] Survey — https://example.org/survey"
SOURCE = {"citation": 1, "label": "Quarry survey", "url": "https://example.org/survey"}
TEXT = "The quarry was measured in 2014."


async def _verify(monkeypatch, source, replies, *, state=None, report=BODY + REFERENCES):
    mock = Mock(side_effect=[SimpleNamespace(text=reply) for reply in replies])
    monkeypatch.setattr(verifier, "call_api", mock)
    result = await verifier.verify_all_citations(
        report, [source], settings=SimpleNamespace(), max_iterations=1, state=state
    )
    return result, mock


@pytest.mark.parametrize(
    "verdict",
    [
        '{"supported":"false"}',
        '{"supported":1}',
        "This claim is untrue.",
        "I cannot confirm that this is true.",
        '{"supported": true, "reason":',
    ],
)
async def test_malformed_verdict_cannot_confirm_a_marker(monkeypatch, verdict):
    result, _ = await _verify(monkeypatch, {**SOURCE, "snippet": TEXT}, [verdict] * 3)
    assert result == TEXT + REFERENCES


@pytest.mark.parametrize("snippet", [{}, {"snippet": ""}, {"snippet": "  "}, {"snippet": None}])
async def test_a_title_alone_cannot_stand_in_for_the_source_text(monkeypatch, snippet):
    result, call = await _verify(monkeypatch, SOURCE | snippet, ['{"supported":true}'])
    assert result == TEXT + REFERENCES
    call.assert_not_called()


async def test_a_structured_verdict_still_confirms_the_marker(monkeypatch):
    result, call = await _verify(monkeypatch, {**SOURCE, "snippet": TEXT}, ['{"supported":true}'])
    assert result == BODY + REFERENCES
    assert call.call_count == 1


@pytest.mark.parametrize("supported", [True, False])
@pytest.mark.parametrize("reason", ["null", "7"])
async def test_a_missing_explanation_does_not_void_a_clear_verdict(monkeypatch, supported, reason):
    verdict = f'{{"supported": {str(supported).lower()}, "reason": {reason}}}'
    state = SimpleNamespace(log=Mock())
    result, call = await _verify(
        monkeypatch, {**SOURCE, "snippet": TEXT}, [verdict, "", ""], state=state
    )
    assert result == (BODY if supported else TEXT) + REFERENCES
    assert call.call_count == 1
    assert state.log.call_count == (0 if supported else 1)


async def test_the_explicit_plain_boolean_requested_on_the_last_attempt_is_accepted(monkeypatch):
    result, call = await _verify(monkeypatch, {**SOURCE, "snippet": TEXT}, ["", "", "true"])
    assert result == BODY + REFERENCES
    assert call.call_count == 3


async def test_a_failed_audit_log_is_visible_without_repeating_the_verdict(monkeypatch, caplog):
    state = SimpleNamespace(log=Mock(side_effect=RuntimeError("log unavailable")))
    result, call = await _verify(
        monkeypatch, {**SOURCE, "snippet": TEXT}, ['{"supported":false}'], state=state
    )
    assert result == TEXT + REFERENCES
    assert call.call_count == 1
    assert "log unavailable" in caplog.text


async def test_references_only_are_not_prose_to_verify(monkeypatch):
    report = REFERENCES.lstrip()
    result, call = await _verify(monkeypatch, {**SOURCE, "snippet": TEXT}, [], report=report)
    assert result == report
    call.assert_not_called()


@pytest.mark.parametrize("heading", ["## Sources of Evidence", "### References and dates"])
async def test_prose_under_a_similarly_named_heading_still_needs_verification(monkeypatch, heading):
    prefix = f"{heading}\n\n"
    result, call = await _verify(
        monkeypatch,
        {**SOURCE, "snippet": TEXT},
        ['{"supported":false}'],
        report=prefix + BODY + REFERENCES,
    )
    assert result == prefix + TEXT + REFERENCES
    assert call.call_count == 1


async def test_placeholder_cleanup_leaves_the_reference_title_untouched(monkeypatch):
    references = REFERENCES.replace("Survey", "Survey [N - North]")
    result, _ = await _verify(
        monkeypatch, SOURCE, [], report="Unnumbered [N - missing]." + references
    )
    assert result == "Unnumbered." + references


async def test_zero_padded_marker_gets_the_same_check_as_its_reference_number(monkeypatch):
    result, call = await _verify(
        monkeypatch,
        {**SOURCE, "snippet": TEXT},
        ['{"supported":false}'],
        report=BODY.replace("[1]", "[01]") + REFERENCES,
    )
    assert result == TEXT + REFERENCES
    assert call.call_count == 1
