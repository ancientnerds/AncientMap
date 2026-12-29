"""The narration queue must not publish incomplete work, drain the shared plan or pay twice."""

import json
from datetime import datetime, timedelta
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from pipeline import database
from pipeline.database import ResearchRequest, TtsPart, TtsRequest
from pipeline.lyra import config, minimax_shared
from pipeline.lyra import tts_generator as tts
from pipeline.utils.job_locks import InstanceLock

PARAGRAPH = "A paragraph about the excavation. " * 4


def refusal(code, message):
    """MiniMax refuses inside an HTTP 200."""
    return httpx.Response(200, json={"base_resp": {"status_code": code, "status_msg": message}})


class MiniMax:
    """The provider behind httpx: one plan window that every call draws from. Nothing is sent."""

    def __init__(self):
        self.percent = {"interval": 90, "weekly": 77}
        self.room = 1000  # calls until the window has only the reserve of the other jobs left
        self.probe_status = 200
        self.fails_on = None  # number of the call that gets `failure` instead of audio
        self.fails_for = None  # words of the text that always get it
        self.failure = refusal(2013, "invalid parameters")
        self.after_a_call = lambda: None
        self.calls = 0
        self.sent = []  # the texts that came back as audio

    def __call__(self, request):
        if request.method == "GET":
            return httpx.Response(self.probe_status, json=self.plan())
        assert request.url.path == tts.MINIMAX_TTS_PATH
        text = json.loads(request.content)["text"]
        self.calls += 1
        if self.fails_on == len(self.sent) or (self.fails_for and self.fails_for in text):
            if isinstance(self.failure, Exception):
                raise self.failure
            return self.failure
        self.sent.append(text)
        self.room -= 1
        self.after_a_call()
        audio = f"<{text.removesuffix(tts.PARAGRAPH_PAUSE)}>".encode().hex()
        return httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": {"audio": audio}})

    def plan(self):
        """The answer recorded for this key on 2026-10-03: percentages of one shared pool."""
        interval = self.percent["interval"] if self.room > 0 else 0
        general = {
            "model_name": "general",
            "current_interval_remaining_percent": interval,
            "current_weekly_remaining_percent": self.percent["weekly"],
        }
        video = {"model_name": "video", "current_weekly_remaining_percent": 100}
        return {"model_remains": [video, general], "base_resp": {"status_code": 0}}

    def a_window_for(self, paragraphs):
        """A new window with room for exactly this many paragraphs."""
        self.room = paragraphs


def connect(minimax, monkeypatch):
    """Put the fake behind the real HTTP client, the real quota probe and the real speech call."""
    client = partial(httpx.Client, transport=httpx.MockTransport(minimax))
    monkeypatch.setattr(httpx, "Client", client)
    monkeypatch.setenv("LYRA_MINIMAX_API_KEY", "test")
    settings = SimpleNamespace(minimax_api_key="test", minimax_base_url=tts.MINIMAX_BASE_URL)
    monkeypatch.setattr(config, "_get_settings", lambda: settings)
    monkeypatch.setattr(minimax_shared, "_QUOTA_CACHE_TTL_SECONDS", 0)
    monkeypatch.setattr(tts, "tag_mp3_ai_generated", Mock())
    monkeypatch.setattr(tts.time, "sleep", Mock())
    return minimax


@pytest.fixture
def speech(monkeypatch):
    return connect(MiniMax(), monkeypatch)


@pytest.fixture
def db(monkeypatch):
    """The real session handling on SQLite. PostgreSQL: tests/postgres/test_tts_parts.py."""
    engine = create_engine("sqlite://")
    columns = ", ".join(column.name for column in ResearchRequest.__table__.columns)
    with engine.begin() as conn:  # its JSONB columns have no SQLite type
        conn.exec_driver_sql(f"CREATE TABLE research_requests ({columns})")
    TtsRequest.__table__.create(engine)
    TtsPart.__table__.create(engine)
    monkeypatch.setattr(
        database, "SessionLocal", sessionmaker(autocommit=False, autoflush=False, bind=engine)
    )
    monkeypatch.setattr(InstanceLock, "try_acquire", Mock(return_value=True))
    monkeypatch.setattr(InstanceLock, "release", Mock())
    yield engine
    engine.dispose()


class Queued:
    """One audio request, read back from the database at every look."""

    def __init__(self, request_id, paper_id):
        self.id, self.paper_id = request_id, paper_id

    def _row(self):
        with database.get_session() as session:
            row = session.get(TtsRequest, self.id)
            session.expunge(row)
            return row

    status = property(lambda self: self._row().status)
    audio_url = property(lambda self: self._row().audio_url)
    error_message = property(lambda self: self._row().error_message)
    chars_generated = property(lambda self: self._row().chars_generated)

    def set(self, **values):
        with database.get_session() as session:
            session.query(TtsRequest).filter(TtsRequest.id == self.id).update(values)

    def publish(self, report):
        """Give the paper a new public text."""
        with database.get_session() as session:
            session.query(ResearchRequest).filter(ResearchRequest.id == self.paper_id).update(
                {"result_json": json.dumps({"published_report": report})}
            )

    def kept(self):
        with database.get_session() as session:
            query = session.query(TtsPart.audio).filter(TtsPart.paper_id == self.paper_id)
            return [row.audio for row in query.order_by(TtsPart.position)]


def _texts(paragraphs, paper=0):
    return [f"Paper {paper}, part {n}. {PARAGRAPH}".strip() for n in range(paragraphs)]


@pytest.fixture
def enqueue(db, speech, monkeypatch, tmp_path):
    """Add a request to the end of the queue, for a new paper or for one that is queued already."""
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    queued = []

    def add(paragraphs=None, *, same_paper_as=None):
        request = Queued(uuid4(), same_paper_as.paper_id if same_paper_as else uuid4())
        with database.get_session() as session:
            if same_paper_as is None:
                session.add(
                    ResearchRequest(id=request.paper_id, user_id="test", question="", effort="")
                )
            session.add(
                TtsRequest(
                    id=request.id,
                    paper_id=request.paper_id,
                    user_id="test",
                    requested_at=datetime(2026, 3, 23) + timedelta(minutes=len(queued)),
                    status="pending",
                    error_message="Quota exhausted",
                )
            )
        if same_paper_as is None:
            request.publish("\n\n".join(_texts(paragraphs, paper=len(queued))))
        queued.append(request)
        return request

    return add


@pytest.fixture
def narration(enqueue):
    return enqueue(paragraphs=2)


def _audio(request):
    return (tts.AUDIO_DIR / request.audio_url.rsplit("/", 1)[1]).read_bytes()


def _narrated(*paragraphs):
    return "".join(f"<{paragraph.strip()}>" for paragraph in paragraphs).encode()


# --- the plan ---------------------------------------------------------------


def test_the_plan_answer_of_this_key_has_room_for_a_paper(narration, speech):
    assert tts.process_pending_tts(None) == 1
    assert narration.status == "done"
    assert len(speech.sent) == 2


@pytest.mark.parametrize("window, percent", [("interval", 20), ("weekly", 25), ("weekly", 0)])
def test_no_paragraph_is_sent_into_the_reserve_of_the_other_jobs(
    narration, speech, window, percent
):
    speech.percent[window] = percent
    assert tts.process_pending_tts(None) == 0
    assert narration.status == "no_quota"
    assert f"{percent}%" in narration.error_message
    assert speech.sent == []


@pytest.mark.parametrize("window, percent", [("interval", 21), ("weekly", 26)])
def test_the_plan_is_open_right_above_the_reserve(narration, speech, window, percent):
    speech.percent[window] = percent
    assert tts.process_pending_tts(None) == 1


def test_a_failed_quota_probe_sends_nothing_and_keeps_the_finished_paragraphs(enqueue, speech):
    paper = enqueue(paragraphs=3)
    speech.a_window_for(paragraphs=2)
    tts.process_pending_tts(None)
    speech.a_window_for(paragraphs=1)
    speech.probe_status = 500
    assert tts.process_pending_tts(None) == 0
    assert (paper.status, paper.audio_url) == ("no_quota", None)
    assert "2 of 3 paragraphs narrated" in paper.error_message
    assert "unknown" in paper.error_message
    assert len(speech.sent) == len(paper.kept()) == 2
    speech.probe_status = 200
    assert tts.process_pending_tts(None) == 1
    assert len(speech.sent) == 3


def test_a_quota_probe_that_fails_midway_keeps_the_paragraph_before_it(narration, speech):
    speech.after_a_call = lambda: setattr(speech, "probe_status", 500)
    assert tts.process_pending_tts(None) == 0
    assert narration.status == "no_quota"
    assert len(speech.sent) == len(narration.kept()) == 1


# --- several windows --------------------------------------------------------


def test_a_paper_over_the_allowance_is_narrated_over_several_days(enqueue, speech):
    paper, texts = enqueue(paragraphs=5), _texts(5)
    for day in (1, 2):
        speech.a_window_for(paragraphs=2)
        # A day has 24 cycles. The later ones find the window used up and send nothing.
        assert [tts.process_pending_tts(None) for _ in range(3)] == [0, 0, 0]
        assert (paper.status, paper.audio_url) == ("no_quota", None)
        assert paper.error_message.startswith(f"{2 * day} of 5 paragraphs narrated")
        assert paper.kept() == [_narrated(text) for text in texts[: 2 * day]]
        tts.tag_mp3_ai_generated.assert_not_called()
        assert list(tts.AUDIO_DIR.iterdir()) == []
    speech.a_window_for(paragraphs=2)
    assert tts.process_pending_tts(None) == 1
    assert (paper.status, paper.error_message) == ("done", None)
    assert paper.chars_generated == sum(len(text) for text in speech.sent)
    assert _audio(paper) == _narrated(*texts)
    assert speech.sent == [text + tts.PARAGRAPH_PAUSE for text in texts]
    assert paper.kept() == []


def test_a_text_changed_between_two_days_starts_over(enqueue, speech):
    paper = enqueue(paragraphs=3)
    speech.a_window_for(paragraphs=2)
    tts.process_pending_tts(None)
    corrected = [PARAGRAPH, PARAGRAPH, PARAGRAPH.replace("excavation", "settlement")]
    paper.publish("\n\n".join(corrected))
    speech.a_window_for(paragraphs=1)
    tts.process_pending_tts(None)
    assert paper.kept() == [_narrated(PARAGRAPH)]
    speech.a_window_for(paragraphs=2)
    assert tts.process_pending_tts(None) == 1
    assert _audio(paper) == _narrated(*corrected)
    assert len(speech.sent) == 2 + 3


def test_a_changed_voice_does_not_join_the_paragraphs_of_the_old_one(enqueue, speech, monkeypatch):
    paper = enqueue(paragraphs=3)
    speech.a_window_for(paragraphs=2)
    tts.process_pending_tts(None)
    monkeypatch.setattr(tts, "VOICE_ID", "another_voice")
    speech.a_window_for(paragraphs=3)
    assert tts.process_pending_tts(None) == 1
    assert paper.status == "done"
    assert len(speech.sent) == 2 + 3


def test_a_narration_cut_off_by_a_restart_continues(enqueue, speech):
    paper = enqueue(paragraphs=3)
    speech.a_window_for(paragraphs=2)
    tts.process_pending_tts(None)
    paper.set(status="generating")  # what a killed container leaves behind
    speech.a_window_for(paragraphs=1)
    assert tts.process_pending_tts(None) == 1
    assert paper.status == "done"
    assert len(speech.sent) == 3


# --- errors -----------------------------------------------------------------


@pytest.mark.parametrize("failure_index", [0, 1])
def test_a_refused_text_is_neither_success_nor_quota_exhaustion(narration, speech, failure_index):
    speech.fails_on = failure_index
    speech.failure = refusal(1026, "input content flagged as sensitive")
    assert tts.process_pending_tts(None) == 0
    assert narration.status == "failed"
    assert "flagged as sensitive" in narration.error_message
    assert narration.audio_url is None
    tts.tag_mp3_ai_generated.assert_not_called()


@pytest.mark.parametrize(
    "failure, status",
    [
        (httpx.ReadTimeout("The read operation timed out"), "pending"),
        (httpx.ConnectError("Name or service not known"), "pending"),
        (httpx.Response(503), "pending"),
        (httpx.Response(429), "pending"),
        (refusal(1002, "rate limit"), "pending"),
        (refusal(1033, "system error"), "pending"),
        (refusal(2062, "Token Plan rate limit reached"), "pending"),
        (refusal(2056, "usage limit exceeded"), "no_quota"),
        (httpx.Response(429, text="Token Plan usage limit reached (2056)"), "no_quota"),
    ],
)
def test_the_next_cycle_continues_after_a_temporary_error(enqueue, speech, failure, status):
    paper = enqueue(paragraphs=6)
    speech.a_window_for(paragraphs=2)
    tts.process_pending_tts(None)
    speech.a_window_for(paragraphs=6)
    speech.fails_on, speech.failure = 2, failure
    assert tts.process_pending_tts(None) == 0
    assert (paper.status, paper.audio_url) == (status, None)
    assert paper.error_message.startswith("2 of 6 paragraphs narrated")
    assert len(paper.kept()) == 2
    speech.fails_on = None
    assert tts.process_pending_tts(None) == 1
    assert paper.status == "done"
    assert len(speech.sent) == 6


@pytest.mark.parametrize("failure", [httpx.Response(401), refusal(1004, "not authorized")])
def test_an_error_that_stays_is_not_retried_for_ever(narration, speech, failure):
    speech.fails_on, speech.failure = 0, failure
    assert tts.process_pending_tts(None) == 0
    assert narration.status == "failed"


def test_a_paper_that_keeps_timing_out_does_not_hold_up_the_others(enqueue, speech):
    first, second = enqueue(paragraphs=2), enqueue(paragraphs=2)
    again = enqueue(same_paper_as=first)
    speech.fails_for, speech.failure = "Paper 0", httpx.ReadTimeout("timed out")
    assert tts.process_pending_tts(None) == 1
    assert (first.status, again.status, second.status) == ("pending", "pending", "done")
    assert speech.calls == 1 + 2  # one lost call for the paper, not one for each of its listeners


def test_a_failed_narration_ends_the_cycle(enqueue, speech):
    first = enqueue(paragraphs=2)
    second = enqueue(paragraphs=2)
    speech.fails_on = 0
    assert tts.process_pending_tts(None) == 0
    assert (first.status, second.status) == ("failed", "pending")
    InstanceLock.release.assert_called_once()


def test_a_new_request_after_a_failure_pays_only_for_the_missing_paragraphs(enqueue, speech):
    failed = enqueue(paragraphs=3)
    speech.fails_on = 2
    tts.process_pending_tts(None)
    speech.fails_on = None
    again = enqueue(same_paper_as=failed)
    assert tts.process_pending_tts(None) == 1
    assert (failed.status, again.status) == ("failed", "done")
    assert len(speech.sent) == 3


def test_a_paper_without_a_text_fails_alone(enqueue, speech):
    empty, other = enqueue(paragraphs=1), enqueue(paragraphs=1)
    empty.publish("")
    assert tts.process_pending_tts(None) == 1
    assert (empty.status, other.status) == ("failed", "done")


@pytest.mark.parametrize("data", [{}, {"audio": ""}, {"audio": " "}])
def test_success_without_audio_fails_before_tagging(speech, data):
    speech.fails_on = 0
    speech.failure = httpx.Response(200, json={"base_resp": {"status_code": 0}, "data": data})
    with pytest.raises(RuntimeError, match="audio"):
        tts.call_minimax_tts("test")


# --- an audio is paid for once ----------------------------------------------


def test_a_second_listener_gets_the_finished_audio_without_a_call(enqueue, speech):
    first = enqueue(paragraphs=5)
    for _ in range(2):
        speech.a_window_for(paragraphs=3)
        tts.process_pending_tts(None)
    second = enqueue(same_paper_as=first)
    waiting = enqueue(paragraphs=1)
    speech.a_window_for(paragraphs=1)
    assert tts.process_pending_tts(None) == 1
    assert (second.status, second.audio_url) == ("done", first.audio_url)
    assert (second.chars_generated, second.error_message) == (first.chars_generated, None)
    assert waiting.status == "done"  # the answer took no turn from the next paper
    assert len(speech.sent) == 5 + 1


def test_a_finished_audio_answers_a_listener_while_the_window_is_used_up(enqueue, speech):
    first = enqueue(paragraphs=2)
    tts.process_pending_tts(None)
    second = enqueue(same_paper_as=first)
    speech.a_window_for(paragraphs=0)
    assert tts.process_pending_tts(None) == 0
    assert (second.status, second.audio_url) == ("done", first.audio_url)


def test_a_stuck_request_of_a_narrated_paper_does_not_narrate_it_again(enqueue, speech):
    stuck = enqueue(paragraphs=5)
    enqueue(same_paper_as=stuck)
    waiting = enqueue(paragraphs=4)
    tts.process_pending_tts(None)
    stuck.set(status="generating", audio_url=None)
    assert tts.process_pending_tts(None) == 1
    assert (stuck.status, waiting.status) == ("done", "done")
    assert len(speech.sent) == 5 + 4


def test_a_corrected_paper_gets_a_new_audio_under_a_new_url(enqueue, speech):
    first = enqueue(paragraphs=2)
    tts.process_pending_tts(None)
    first.publish("\n\n".join([PARAGRAPH, PARAGRAPH.replace("excavation", "settlement")]))
    second = enqueue(same_paper_as=first)
    assert tts.process_pending_tts(None) == 1
    assert second.audio_url != first.audio_url
    assert b"settlement" in _audio(second)
    assert len(speech.sent) == 2 + 2


def test_an_audio_whose_file_is_gone_is_made_again(enqueue, speech):
    first = enqueue(paragraphs=2)
    tts.process_pending_tts(None)
    [path] = tts.AUDIO_DIR.iterdir()
    path.unlink()
    second = enqueue(same_paper_as=first)
    assert tts.process_pending_tts(None) == 1
    assert _audio(second)
    assert len(speech.sent) == 2 + 2


def test_a_file_that_was_not_finished_is_no_audio(narration, speech):
    """The run dies while it marks the MP3. The next one uses the stored paragraphs."""
    tts.tag_mp3_ai_generated.side_effect = KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        tts.process_pending_tts(None)
    assert (narration.status, len(narration.kept())) == ("generating", 2)
    tts.tag_mp3_ai_generated.side_effect = None
    assert tts.process_pending_tts(None) == 1
    assert narration.status == "done"
    assert tts.tag_mp3_ai_generated.call_count == 2
    assert len(speech.sent) == 2


def test_a_paper_queued_twice_is_narrated_once(enqueue, speech):
    first = enqueue(paragraphs=3)
    second = enqueue(same_paper_as=first)
    other = enqueue(paragraphs=1)
    assert tts.process_pending_tts(None) == 1
    assert (first.status, second.status, other.status) == ("done", "done", "pending")
    assert first.audio_url == second.audio_url
    assert len(speech.sent) == 3


# --- the order --------------------------------------------------------------


def test_one_cycle_narrates_only_the_oldest_paper(enqueue):
    first = enqueue(paragraphs=3)
    second = enqueue(paragraphs=2)
    assert tts.process_pending_tts(None) == 1
    assert (first.status, second.status) == ("done", "pending")


def test_a_shorter_paper_passes_the_one_the_window_closed_on(enqueue, speech):
    long, short = enqueue(paragraphs=9), enqueue(paragraphs=2)
    speech.a_window_for(paragraphs=3)
    assert tts.process_pending_tts(None) == 0
    assert (len(long.kept()), short.status) == (3, "pending")
    speech.a_window_for(paragraphs=3)
    assert tts.process_pending_tts(None) == 1
    assert (long.status, short.status) == ("no_quota", "done")
    assert tts.process_pending_tts(None) == 0
    assert len(long.kept()) == 4  # the rest of the window goes to the long paper


def test_a_longer_paper_does_not_pass_the_one_the_window_closed_on(enqueue, speech):
    first, second = enqueue(paragraphs=5), enqueue(paragraphs=4)
    speech.a_window_for(paragraphs=3)
    tts.process_pending_tts(None)
    speech.a_window_for(paragraphs=3)
    assert tts.process_pending_tts(None) == 1
    assert (first.status, second.status) == ("done", "pending")


def test_a_second_run_leaves_the_queue_to_the_one_that_narrates(narration, speech):
    InstanceLock.try_acquire.return_value = False
    assert tts.process_pending_tts(None) == 0
    assert narration.status == "pending"
    assert speech.sent == []


def test_an_empty_queue_is_no_work(db, speech):
    assert tts.process_pending_tts(None) == 0
