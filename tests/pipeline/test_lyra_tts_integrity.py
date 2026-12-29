"""The narration queue must not publish incomplete work or guess the budget."""

import json
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, make_transient_to_detached

from pipeline.database import TtsRequest
from pipeline.lyra import tts_generator as tts


@pytest.fixture
def client(monkeypatch):
    client = MagicMock()
    client.__enter__.return_value = client
    monkeypatch.setattr(tts.httpx, "Client", Mock(return_value=client))
    monkeypatch.setenv("LYRA_MINIMAX_API_KEY", "test")
    return client


@pytest.mark.parametrize(
    "usage", [{}, {"current_interval_usage_count": 1}, {"current_interval_total_count": 100}]
)
def test_missing_speech_measurements_do_not_invent_available_characters(client, usage):
    response = client.get.return_value
    response.status_code = 200
    response.json.return_value = {"model_remains": [{"model_name": "speech-hd", **usage}]}
    assert tts.check_speech_quota() == -1


def test_zero_usage_is_valid(client):
    response = client.get.return_value
    response.status_code = 200
    response.json.return_value = {
        "model_remains": [
            {
                "model_name": "speech-hd",
                "current_interval_usage_count": 0,
                "current_interval_total_count": 1234,
            }
        ]
    }
    assert tts.check_speech_quota() == 1234


@pytest.mark.parametrize("data", [{}, {"audio": ""}, {"audio": " "}])
def test_success_without_audio_fails_before_tagging(client, data):
    client.post.return_value.json.return_value = {"base_resp": {"status_code": 0}, "data": data}
    with pytest.raises(RuntimeError, match="audio"):
        tts.call_minimax_tts("test")


def test_queue_reads_the_request_id_before_its_session_expires(monkeypatch):
    request_id = uuid4()
    item = TtsRequest(
        id=request_id, paper_id=uuid4(), status="pending", requested_at=None, user_id="test"
    )
    make_transient_to_detached(item)

    @contextmanager
    def fake_session():
        # An unbound identity map exercises expire_on_commit without a database.
        with Session() as identity_map:
            identity_map.add(item)
            session = MagicMock()
            session.query.return_value.filter.return_value.order_by.return_value.first.return_value = item
            yield session
            identity_map.commit()

    generate = Mock(return_value=("/test.mp3", 123))
    monkeypatch.setattr(tts, "get_session", fake_session)
    monkeypatch.setattr(tts, "generate_paper_audio", generate)
    assert tts.process_pending_tts(None) == 1
    generate.assert_called_once_with(str(request_id), None)


@pytest.fixture
def narration(monkeypatch, tmp_path):
    row = SimpleNamespace(
        id="one",
        paper_id="paper",
        user_id="test",
        status="pending",
        requested_at=None,
        audio_url=None,
        error_message="Quota exhausted",
    )
    text = "A paragraph about the excavation. " * 4
    paper = SimpleNamespace(
        id="paper", slug="paper", result_json=json.dumps({"report": text + "\n\n" + text})
    )
    session = MagicMock()
    request = MagicMock()
    request.first.return_value = row
    request.order_by.return_value.first.return_value = row
    report = MagicMock()
    report.first.return_value = paper
    session.query.side_effect = lambda cls: SimpleNamespace(
        filter=lambda *args: request if cls is TtsRequest else report
    )
    monkeypatch.setattr(tts, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(tts, "check_speech_quota", Mock(return_value=9000))
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(tts, "tag_mp3_ai_generated", Mock())
    monkeypatch.setattr(tts, "call_minimax_tts", Mock(return_value=b"test"))
    monkeypatch.setattr(tts.time, "sleep", Mock())
    return row


@pytest.mark.parametrize("failure_index", [0, 1])
def test_synthesis_error_is_neither_success_nor_quota_exhaustion(narration, failure_index):
    tts.call_minimax_tts.side_effect = [b"test"] * failure_index + [RuntimeError("bad response")]
    assert tts.process_pending_tts(None) == 0
    assert narration.status == "failed"
    assert narration.audio_url is None
    tts.tag_mp3_ai_generated.assert_not_called()


def test_quota_interrupt_does_not_publish_a_partial_narration(narration):
    tts.check_speech_quota.side_effect = [9000, 0]
    assert tts.process_pending_tts(None) == 1
    assert narration.status == "no_quota"
    assert narration.audio_url is None
    tts.tag_mp3_ai_generated.assert_not_called()


def test_insufficient_budget_for_the_full_paper_spends_no_partial_request(narration):
    tts.check_speech_quota.return_value = tts.BUDGET_SAFETY_BUFFER + 180
    assert tts.process_pending_tts(None) == 1
    assert narration.status == "no_quota"
    tts.call_minimax_tts.assert_not_called()


def test_successful_retry_clears_the_previous_quota_error(narration):
    assert tts.process_pending_tts(None) == 1
    assert narration.status == "done"
    assert narration.error_message is None
    assert tts.call_minimax_tts.call_count == 2


def test_audio_job_copies_attributes_before_marking_the_request_generating(monkeypatch, tmp_path):
    from pipeline.database import ResearchRequest

    request_id, paper_id = uuid4(), uuid4()
    request = TtsRequest(id=request_id, paper_id=paper_id, status="pending", user_id="test")
    paper = ResearchRequest(
        id=paper_id, slug="slug", result_json=json.dumps({"report": "text" * 50})
    )
    make_transient_to_detached(request)
    make_transient_to_detached(paper)

    @contextmanager
    def fake_session():
        with Session() as identity_map:
            identity_map.add_all([request, paper])
            session = MagicMock()
            session.query.return_value.filter.return_value.first.side_effect = [request, paper]
            session.commit.side_effect = identity_map.expire_all
            yield session

    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(tts, "get_session", fake_session)
    monkeypatch.setattr(tts, "check_speech_quota", Mock(return_value=0))
    monkeypatch.setattr(tts, "call_minimax_tts", Mock())
    assert tts.generate_paper_audio(str(request_id), None) == ("", 0)
    tts.call_minimax_tts.assert_not_called()
