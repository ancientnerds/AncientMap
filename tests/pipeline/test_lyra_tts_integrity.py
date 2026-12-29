"""The narration queue must not publish incomplete work or guess the budget."""

import json
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, make_transient_to_detached

from pipeline.database import ResearchRequest, TtsRequest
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
            queue = session.query.return_value.filter.return_value.order_by.return_value
            queue.first.return_value = item
            queue.all.return_value = [item]
            yield session
            identity_map.commit()

    generate = Mock(return_value=("/test.mp3", 123))
    monkeypatch.setattr(tts, "get_session", fake_session)
    monkeypatch.setattr(tts, "generate_paper_audio", generate)
    assert tts.process_pending_tts(None) == 1
    generate.assert_called_once_with(str(request_id), None)


PARAGRAPH = "A paragraph about the excavation. " * 4


@pytest.fixture
def enqueue(monkeypatch, tmp_path):
    """Add a request for a paper of `paragraphs` paragraphs to the end of the queue."""
    rows, papers = [], {}

    def add(name, paragraphs):
        row = SimpleNamespace(
            id=name,
            paper_id=name,
            status="pending",
            user_id="test",
            requested_at=None,
            audio_url=None,
            error_message="Quota exhausted",
        )
        report = "\n\n".join([PARAGRAPH] * paragraphs)
        rows.append(row)
        papers[name] = SimpleNamespace(
            id=name, slug=name, result_json=json.dumps({"report": report})
        )
        return row

    def select(entity, criterion):
        wanted = criterion.right.value
        if isinstance(wanted, list):  # the waiting requests: status IN (...)
            waiting = [row for row in rows if row.status in wanted]
            ordered = SimpleNamespace(all=lambda: waiting, first=lambda: next(iter(waiting), None))
            return SimpleNamespace(order_by=lambda *_: ordered)
        found = (
            papers[wanted]
            if entity is ResearchRequest
            else next(row for row in rows if row.id == wanted)
        )
        return SimpleNamespace(first=lambda: found)

    session = SimpleNamespace(
        query=lambda entity: SimpleNamespace(filter=lambda criterion: select(entity, criterion)),
        commit=lambda: None,
    )
    monkeypatch.setattr(tts, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(tts, "check_speech_quota", Mock(return_value=9000))
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(tts, "tag_mp3_ai_generated", Mock())
    monkeypatch.setattr(tts, "call_minimax_tts", Mock(return_value=b"test"))
    monkeypatch.setattr(tts.time, "sleep", Mock())
    return add


@pytest.fixture
def narration(enqueue):
    return enqueue("one", paragraphs=2)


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


def test_a_paper_over_the_daily_allowance_does_not_block_the_queue(enqueue):
    long = enqueue("long", paragraphs=100)
    short = enqueue("short", paragraphs=2)
    assert len(PARAGRAPH) * 100 > tts.check_speech_quota.return_value
    tts.process_pending_tts(None)
    assert (short.status, short.audio_url) == ("done", "/data/audio/short.mp3")
    assert (long.status, long.audio_url) == ("no_quota", None)
    assert tts.call_minimax_tts.call_count == 2  # nothing spent on the paper that cannot fit


def test_one_cycle_narrates_only_the_oldest_paper_that_fits(enqueue):
    first = enqueue("first", paragraphs=2)
    second = enqueue("second", paragraphs=2)
    assert tts.process_pending_tts(None) == 1
    assert (first.status, second.status) == ("done", "pending")


def test_a_failed_narration_ends_the_cycle(enqueue):
    first = enqueue("first", paragraphs=2)
    second = enqueue("second", paragraphs=2)
    tts.call_minimax_tts.side_effect = RuntimeError("bad response")
    assert tts.process_pending_tts(None) == 0
    assert (first.status, second.status) == ("failed", "pending")


def test_successful_retry_clears_the_previous_quota_error(narration):
    assert tts.process_pending_tts(None) == 1
    assert narration.status == "done"
    assert narration.error_message is None
    assert tts.call_minimax_tts.call_count == 2


def test_audio_job_copies_attributes_before_marking_the_request_generating(monkeypatch, tmp_path):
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
