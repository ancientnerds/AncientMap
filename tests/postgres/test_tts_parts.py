# SPDX-License-Identifier: AGPL-3.0-only
"""A narration of several days on PostgreSQL: commits, the run lock and migration 0036."""

import json
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from pipeline import database
from pipeline.database import ResearchRequest, TtsPart, TtsRequest
from pipeline.lyra import tts_generator as tts
from pipeline.utils import job_locks
from tests.pipeline.test_lyra_tts_integrity import PARAGRAPH, MiniMax, connect

pytestmark = pytest.mark.integration
MIGRATION = Path(__file__).resolve().parents[2] / "migrations/0036_tts_parts.sql"


@pytest.fixture
def speech(monkeypatch, tmp_path):
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    return connect(MiniMax(), monkeypatch)


@pytest.fixture
def paper(pg_engine, monkeypatch, speech):
    """One queued paper of five paragraphs. The table for its parts comes from the migration."""
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    monkeypatch.setattr(job_locks, "engine", pg_engine)
    ResearchRequest.__table__.create(pg_engine)
    TtsRequest.__table__.create(pg_engine)
    with pg_engine.begin() as conn:
        for _ in range(2):  # idempotent
            conn.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))
    paper_id = uuid4()
    report = "\n\n".join([PARAGRAPH] * 5)
    with database.get_session() as session:
        session.add(
            ResearchRequest(
                id=paper_id,
                user_id="test",
                question="",
                effort="",
                result_json=json.dumps({"published_report": report}),
            )
        )
        session.add(TtsRequest(paper_id=paper_id, user_id="test"))
    return paper_id


def _committed(engine):
    """What another connection sees: the request and the number of stored paragraphs."""
    with engine.connect() as conn:
        request = conn.exec_driver_sql("SELECT status, audio_url FROM tts_requests").one()
        parts = conn.exec_driver_sql("SELECT count(*) FROM tts_parts").scalar_one()
        return *request, parts


def test_the_migration_creates_the_table_of_the_model(paper, pg_engine):
    def shape():
        table = inspect(pg_engine)
        return (
            [
                (column["name"], str(column["type"]), column["nullable"])
                for column in table.get_columns("tts_parts")
            ],
            table.get_pk_constraint("tts_parts"),
            table.get_foreign_keys("tts_parts"),
        )

    migrated = shape()
    TtsPart.__table__.drop(pg_engine)
    TtsPart.__table__.create(pg_engine)
    assert migrated == shape()


def test_every_paragraph_is_committed_before_the_next_one_is_paid_for(paper, pg_engine, speech):
    seen = []
    speech.after_a_call = lambda: seen.append(_committed(pg_engine))
    speech.a_window_for(paragraphs=3)
    assert tts.process_pending_tts(None) == 0
    assert seen == [("generating", None, n) for n in range(3)]
    assert _committed(pg_engine) == ("no_quota", None, 3)
    speech.a_window_for(paragraphs=2)
    assert tts.process_pending_tts(None) == 1
    status, audio_url, parts = _committed(pg_engine)
    assert (status, parts) == ("done", 0)
    audio = (tts.AUDIO_DIR / audio_url.rsplit("/", 1)[1]).read_bytes()
    assert audio == f"<{PARAGRAPH.strip()}>".encode() * 5
    assert len(speech.sent) == 5


def test_a_killed_run_leaves_its_finished_paragraphs_to_the_next_one(paper, pg_engine, speech):
    def kill():
        if len(speech.sent) == 3:
            raise KeyboardInterrupt

    speech.after_a_call = kill
    with pytest.raises(KeyboardInterrupt):
        tts.process_pending_tts(None)
    assert _committed(pg_engine) == ("generating", None, 2)
    speech.after_a_call = lambda: None
    assert tts.process_pending_tts(None) == 1
    # Only the paragraph under way when the run died is sent a second time.
    assert len(speech.sent) == 5 + 1


def test_two_runs_at_once_pay_for_a_paper_once(paper, pg_engine, speech):
    second_runs = []

    def second_run():
        if not second_runs:
            second_runs.append(None)
            second_runs[0] = tts.process_pending_tts(None)

    speech.after_a_call = second_run
    assert tts.process_pending_tts(None) == 1
    assert second_runs == [0]
    assert len(speech.sent) == 5


def test_a_deleted_paper_takes_its_paragraphs_with_it(paper, pg_engine, speech):
    speech.a_window_for(paragraphs=3)
    tts.process_pending_tts(None)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM research_requests")
    assert _committed(pg_engine) == ("no_quota", None, 0)


def test_a_request_sent_during_the_last_paragraph_is_answered_without_a_call(
    paper, pg_engine, speech
):
    """A listener asks while another connection narrates the paper."""

    def ask():
        if len(speech.sent) == 5:
            with database.get_session() as session:
                session.add(TtsRequest(paper_id=paper, user_id="second"))

    speech.after_a_call = ask
    assert tts.process_pending_tts(None) == 1
    with pg_engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT DISTINCT status, audio_url FROM tts_requests").all()
    assert [status for status, _ in rows] == ["done"]
    assert len(speech.sent) == 5


def test_a_publication_the_database_lost_is_repeated_without_a_call(
    paper, pg_engine, speech, monkeypatch
):
    """The MP3 has its name and the run dies before the commit."""
    real = tts._publish
    monkeypatch.setattr(tts, "_publish", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        tts.process_pending_tts(None)
    assert _committed(pg_engine) == ("generating", None, 5)
    monkeypatch.setattr(tts, "_publish", real)
    speech.a_window_for(paragraphs=0)
    tts.process_pending_tts(None)
    status, audio_url, parts = _committed(pg_engine)
    assert (status, parts) == ("done", 0)
    assert (tts.AUDIO_DIR / audio_url.rsplit("/", 1)[1]).exists()
    assert len(speech.sent) == 5
