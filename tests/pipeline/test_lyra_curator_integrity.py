"""Bad model output must not count as processing the paper backlog."""

import json
from contextlib import nullcontext
from datetime import datetime
from unittest.mock import MagicMock, Mock

import pytest

from pipeline import database
from pipeline.lyra import config, curator, minimax_limiter, thinking_log
from pipeline.utils import notify


@pytest.mark.parametrize("existing", [False, True])
def test_zero_confidence_is_a_real_measurement(existing):
    session = MagicMock()
    session.execute.return_value.fetchone.return_value = Mock(status="open") if existing else None
    result = {"claim_updates": [{"text": "Claim", "status": "open", "confidence": 0.0}]}
    stats = curator._apply_curator_output(session, result)
    assert stats["claims"] == 1
    assert session.execute.call_args.args[1]["conf"] == 0.0


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"claim_updates": None, "connections": [], "hypotheses": [], "summary": "done"},
        {"claim_updates": [], "hypotheses": [], "summary": "done"},
    ],
)
def test_missing_sections_do_not_advance_the_cursor(monkeypatch, payload):
    paper = {
        "request_id": "one",
        "question": "Where?",
        "excerpt": "A dig",
        "completed_at": datetime(2026, 9, 1),
    }
    monkeypatch.setattr(curator, "_gather_inputs", lambda session: {"papers": [paper]})
    monkeypatch.setattr(database, "get_session", lambda: nullcontext(MagicMock()))
    monkeypatch.setattr(minimax_limiter, "bind_low_priority", Mock())
    response = config.NormalizedResponse(content=[config.TextBlock(text=json.dumps(payload))])
    monkeypatch.setattr(config, "call_api", Mock(return_value=response))
    monkeypatch.setattr(notify, "send_discord_webhook", Mock())
    monkeypatch.setattr(curator, "_archive_curator_pass", Mock())
    monkeypatch.setattr(curator, "_apply_curator_output", Mock(wraps=curator._apply_curator_output))
    logged = Mock()
    monkeypatch.setattr(thinking_log, "log_thinking", logged)

    curator.run_curator_pass()

    assert logged.call_args.args[2] == {"failed": True}
    curator._apply_curator_output.assert_not_called()
