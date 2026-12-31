# SPDX-License-Identifier: AGPL-3.0-only
"""The film studio's deliveries on PostgreSQL: migration 0037, the route, commits and repeats."""

from __future__ import annotations

import threading
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from api.routes import studio_knowledge
from pipeline import database
from pipeline.lyra import film_knowledge as fk
from pipeline.lyra import film_knowledge_rules as rules
from tests.film_delivery import FILM, SITE_ID, TITLE, delivery
from tests.postgres.test_api_jobs import site_db as site_db

pytestmark = pytest.mark.integration
MIGRATION = Path(__file__).resolve().parents[2] / "migrations/0037_film_knowledge.sql"
KEY = {"X-Internal-Key": "studio-key"}


@pytest.fixture
def studio(pg_engine, site_db, monkeypatch):
    """The studio's client. The tables come from the migration, the index is not reachable."""
    site_db.execute(
        text(
            "INSERT INTO unified_sites (id, name, source_id, source_record_id, lat, lon, country) "
            "VALUES (:id, 'Sample Hill', 'ancient_nerds', 'a', 1, 2, 'Norway')"
        ),
        {"id": SITE_ID},
    )
    site_db.execute(text("CREATE TABLE card_stats (site_id uuid, card_description text)"))
    site_db.commit()
    with pg_engine.begin() as conn:
        for _ in range(2):  # idempotent
            conn.exec_driver_sql(MIGRATION.read_text(encoding="utf-8"))
    monkeypatch.setattr(studio_knowledge, "SessionLocal", sessionmaker(bind=pg_engine))
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=pg_engine))
    monkeypatch.setenv("STUDIO_KNOWLEDGE_KEY", KEY["X-Internal-Key"])
    monkeypatch.setattr(studio_knowledge, "_index", lambda film: None)
    monkeypatch.setattr(studio_knowledge.film_fact_index, "counts", lambda films: None)
    app = FastAPI()
    app.include_router(studio_knowledge.router)

    def db():
        with Session(pg_engine) as session:
            yield session

    app.dependency_overrides[studio_knowledge.get_db] = db
    return TestClient(app)


def _send(client, payload=None, **params):
    response = client.post("/knowledge", json=payload or delivery(), headers=KEY, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _rows(engine, sql):
    with engine.connect() as conn:
        return [tuple(row) for row in conn.exec_driver_sql(sql)]


def test_a_delivery_is_stored_and_a_repeated_one_changes_nothing(studio, pg_engine):
    first = _send(studio)
    assert first["changed"] is True and first["dry_run"] is False
    assert first["site"] == {
        "id": SITE_ID,
        "name": "Sample Hill",
        "url": "https://ancientnerds.com/sites/norway/sample-hill-5a3b1e00",
    }
    assert first["facts"] == {
        "received": 4, "stands": 2, "new": 2, "updated": 0, "withdrawn": 0,
        "refused": 1, "left_out": 1,
    }  # fmt: skip
    assert first["refused"] == [{"id": "x2", "reason": "status is 'not confirmed', not confirmed"}]
    assert (first["sources"], first["notes"]) == (2, {"open": 1, "new": 1, "refused": []})
    before = _rows(pg_engine, "SELECT film, fact_id, changed_at FROM film_facts ORDER BY 2")

    again = _send(studio)
    assert again["changed"] is False and again["receipt"] is None
    assert again["facts"]["stands"] == 2 and again["facts"]["new"] == 0
    assert again["refused"] == first["refused"] and again["notes"] == {
        "open": 1,
        "new": 0,
        "refused": [],
    }
    assert _rows(pg_engine, "SELECT film, fact_id, changed_at FROM film_facts ORDER BY 2") == before
    assert _rows(pg_engine, "SELECT count(*) FROM film_knowledge_receipts") == [(1,)]


def test_a_dry_run_answers_the_same_and_writes_nothing(studio, pg_engine):
    dry = _send(studio, dry_run=True)
    assert dry["facts"]["new"] == 2 and dry["dry_run"] is True and dry["receipt"] is None
    for table in ("film_knowledge", "film_facts", "film_page_notes", "film_knowledge_receipts"):
        assert _rows(pg_engine, f"SELECT count(*) FROM {table}") == [(0,)]


def test_two_deliveries_of_one_film_at_a_time_wait_for_each_other(studio, pg_engine):
    """Without the lock both would find no film and one would break on its primary key."""
    answers = []
    with Session(pg_engine) as session:
        fk.store(session, rules.read_delivery(delivery()), datetime.now(UTC))
        second = threading.Thread(target=lambda: answers.append(_send(studio)))
        second.start()
        second.join(timeout=0.5)
        assert second.is_alive()
        session.commit()
    second.join(timeout=20)
    assert [answer["changed"] for answer in answers] == [False]
    assert _rows(pg_engine, "SELECT count(*) FROM film_knowledge_receipts") == [(1,)]


def test_a_film_keeps_its_studio_folder_when_a_delivery_names_none(studio, pg_engine):
    _send(studio, delivery(studio_film="an20270103-an-sample-hill-lamp"))
    _send(studio)
    assert _rows(pg_engine, "SELECT studio_film FROM film_knowledge") == [
        ("an20270103-an-sample-hill-lamp",)
    ]


def test_a_changed_a_missing_and_a_returning_row(studio, pg_engine):
    _send(studio)
    changed = delivery()
    changed["knowledge"]["facts"][0]["contested"] = True
    changed["knowledge"]["facts"].pop(1)
    changed["knowledge"]["left_out"].append({"id": "c2", "reason": "the same as c1"})
    second = _send(studio, changed)
    assert (second["facts"]["updated"], second["facts"]["withdrawn"]) == (1, 1)
    assert second["facts"]["stands"] == 1
    assert _rows(pg_engine, "SELECT fact_id, contested, withdrawn_reason FROM film_facts ORDER BY 1") == [
        ("c1", True, None),
        ("c2", True, "the same as c1"),
    ]  # fmt: skip
    gone = deepcopy(changed)
    gone["knowledge"]["left_out"][-1]["reason"] = "a better reason"
    assert _send(studio, gone)["facts"]["withdrawn"] == 0
    assert _rows(pg_engine, "SELECT withdrawn_reason FROM film_facts WHERE fact_id = 'c2'") == [
        ("a better reason",)
    ]
    third = _send(studio)
    assert (third["facts"]["stands"], third["facts"]["updated"], third["facts"]["new"]) == (2, 2, 0)


def test_the_same_delivery_brings_in_what_a_corrected_rule_changes(studio, pg_engine, monkeypatch):
    evidence = rules.no_evidence
    monkeypatch.setattr(
        rules, "no_evidence", lambda row, ids: "wrong" if row["id"] == "c2" else evidence(row, ids)
    )
    assert _send(studio)["facts"]["stands"] == 1
    monkeypatch.setattr(rules, "no_evidence", evidence)
    again = _send(studio)
    assert again["changed"] is True and again["facts"]["stands"] == 2
    assert _rows(pg_engine, "SELECT count(*) FROM film_facts WHERE withdrawn_reason IS NULL") == [
        (2,)
    ]
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE film_knowledge SET site_id = NULL")
    assert _send(studio)["changed"] is True
    assert _rows(pg_engine, "SELECT site_id::text FROM film_knowledge") == [(SITE_ID,)]


def test_the_owners_yes_taken_back_withdraws_every_fact(studio, pg_engine):
    _send(studio)
    # His word is gone from the order by then, the text may be another one, and the page too.
    taken_back = delivery(withdrawn="the text is wrong", script="another text")
    del taken_back["order"]["words"]
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE unified_sites SET scope_status = 'retired'")
    gone = _send(studio, taken_back)
    assert (gone["changed"], gone["facts"]["stands"], gone["facts"]["withdrawn"]) == (True, 0, 2)
    assert gone["notes"] == {"open": 0, "new": 0, "refused": []}
    assert _rows(pg_engine, "SELECT state FROM film_page_notes") == [("gone",)]
    assert _send(studio, taken_back)["changed"] is False
    with Session(pg_engine) as session:
        assert fk.standing_facts(session, datetime.now(UTC)) == []
    state = studio.get("/knowledge", headers=KEY).json()
    assert state["films"][0]["state"] == "withdrawn" and state["totals"]["facts"] == 0
    assert (state["totals"]["notes_open"], state["films"][0]["refused"][0]["id"]) == (0, "x2")
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE unified_sites SET scope_status = NULL")
    back = _send(studio)
    assert (back["facts"]["stands"], back["notes"]["open"]) == (2, 1)


def test_a_film_that_is_not_here_cannot_be_withdrawn(studio):
    answer = studio.post("/knowledge", json={"film": "nowhere", "withdrawn": "x"}, headers=KEY)
    assert (answer.status_code, answer.json()) == (
        422,
        {"problems": ["no film 'nowhere' is here to withdraw"]},
    )


def test_a_published_film_is_named_only_from_its_hour_and_stays_published(studio, pg_engine):
    hour = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)
    video = {"youtube_id": "abcdefghijk", "public_at": hour.isoformat()}
    _send(studio, delivery(video=video))
    _send(studio)  # without a video: says nothing about it
    with Session(pg_engine) as session:
        before = fk.standing_facts(session, hour - timedelta(seconds=1), keys=[(FILM, "c1")])
        after = fk.standing_facts(session, hour, keys=[(FILM, "c1")])
    assert [(f.public_title, f.video_id) for f in before] == [(None, None)]
    assert [(f.public_title, f.video_id) for f in after] == [(TITLE, "abcdefghijk")]
    assert (after[0].site.name, after[0].site.country) == ("Sample Hill", "Norway")


def test_a_release_that_was_called_off_names_no_film_at_its_old_hour(studio, pg_engine):
    planned = datetime.now(UTC) + timedelta(days=1)
    video = {"youtube_id": "abcdefghijk", "public_at": planned.isoformat()}
    _send(studio, delivery(video=video))
    _send(studio)
    assert _rows(pg_engine, "SELECT youtube_id, public_at FROM film_knowledge") == [(None, None)]


@pytest.mark.parametrize("hours", [-1, 1])
def test_a_text_after_a_withdrawal_never_inherits_the_video_of_the_old_one(
    studio, pg_engine, hours
):
    hour = datetime.now(UTC) + timedelta(hours=hours)
    _send(studio, delivery(video={"youtube_id": "abcdefghijk", "public_at": hour.isoformat()}))
    _send(studio, {"film": FILM, "withdrawn": "the text is wrong"})
    _send(studio)
    with Session(pg_engine) as session:
        facts = fk.standing_facts(session, hour + timedelta(days=3))
    assert {(fact.public_title, fact.video_id) for fact in facts} == {(None, None)}


def test_a_note_about_words_that_the_page_does_not_have_never_reaches_the_owner(studio, pg_engine):
    def words(page_says):
        payload = delivery()
        payload["knowledge"]["page_notes"][0] |= {"kind": "contradicts", "page_says": page_says}
        return payload

    with pg_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE unified_sites SET description = 'The room  is dark. [1]'")
    refused = _send(studio, words("The room is bright."))["notes"]
    assert (refused["open"], refused["refused"][0]["reason"]) == (
        0,
        "the page does not say these words (page_says)",
    )
    assert (
        studio.get("/knowledge", headers=KEY).json()["films"][0]["refused_notes"]
        == refused["refused"]
    )
    assert _send(studio, words("The room is dark."))["notes"]["open"] == 1
    note_id = _rows(pg_engine, "SELECT id FROM film_page_notes WHERE state = 'open'")[0][0]
    assert fk.main(["decide", str(note_id), "written", "--words", "journal 1"]) == 0
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE unified_sites SET description = 'The room was lit in 1911.'")
    assert _send(studio, words("The room is dark."))["notes"] == {
        "open": 0,
        "new": 0,
        "refused": [],
    }


def test_a_proposal_is_decided_once_and_no_delivery_opens_it_again(studio, pg_engine):
    _send(studio)
    (note_id, state) = _rows(pg_engine, "SELECT id, state FROM film_page_notes")[0]
    assert state == "open"
    without = delivery()
    without["knowledge"]["page_notes"] = []
    assert _send(studio, without)["notes"] == {"open": 0, "new": 0, "refused": []}
    assert _rows(pg_engine, "SELECT state FROM film_page_notes") == [("gone",)]
    with pytest.raises(SystemExit):
        fk.main(["decide", str(note_id), "accepted", "--words", "ja"])
    assert _send(studio)["notes"] == {"open": 1, "new": 1, "refused": []}
    assert fk.main(["decide", str(note_id), "declined", "--words", "bleibt so"]) == 0
    better = deepcopy(delivery())
    better["knowledge"]["page_notes"][0]["proposal"] = "Another sentence."
    assert _send(studio, better)["notes"] == {"open": 0, "new": 0, "refused": []}
    assert _rows(pg_engine, "SELECT state, decision_words, proposal FROM film_page_notes") == [
        ("declined", "bleibt so", delivery()["knowledge"]["page_notes"][0]["proposal"])
    ]


def test_the_commands_list_and_refuse(studio, capsys):
    _send(studio)
    assert fk.main(["notes"]) == 0
    assert "description, missing" in capsys.readouterr().out
    for command in (["decide", "999", "accepted", "--words", "ja"], ["decide", "1", "written", "--words", " "]):  # fmt: skip
        with pytest.raises(SystemExit):
            fk.main(command)


def test_the_state_for_the_dashboard(studio):
    _send(studio)
    state = studio.get("/knowledge", headers=KEY).json()
    assert state["totals"] == {
        "films": 1, "public": 0, "facts": 2, "contested": 1, "sources": 2,
        "refused": 1, "notes_open": 1, "indexed": None,
    }  # fmt: skip
    (film,) = state["films"]
    assert (film["state"], film["text_approved_on"], film["indexed"]) == (
        "approved",
        "2026-12-31",
        None,
    )
    assert film["refused"][0]["id"] == "x2" and film["notes"][0]["state"] == "open"
    assert film["left_out"] == 1 and film["site"]["name"] == "Sample Hill"


def test_a_site_without_a_page_refuses_the_delivery_and_later_loses_only_the_link(
    studio, pg_engine
):
    other = delivery(site_page="https://ancientnerds.com/sites/norway/nowhere-00000000")
    response = studio.post("/knowledge", json=other, headers=KEY)
    assert response.status_code == 422
    assert response.json() == {"problems": ["no site page of ours ends in 00000000"]}
    _send(studio)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("UPDATE unified_sites SET scope_status = 'retired'")
    assert studio.post("/knowledge", json=delivery(), headers=KEY).status_code == 422
    with Session(pg_engine) as session:
        facts = fk.standing_facts(session, datetime.now(UTC))
    assert len(facts) == 2 and all(fact.site is None for fact in facts)
    with pg_engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM unified_sites")
    assert _rows(pg_engine, "SELECT site_id FROM film_knowledge") == [(None,)]
    assert _rows(pg_engine, "SELECT count(*) FROM film_facts") == [(2,)]


def test_a_film_that_arrives_while_the_state_is_read_waits_for_the_next_answer(studio, pg_engine):
    _send(studio)
    other = delivery(film="another-film")
    other["order"]["slug"] = "another-film"

    class Late(Session):
        sent = False

        def scalars(self, *args, **kwargs):
            got = super().scalars(*args, **kwargs)
            if not Late.sent:
                Late.sent = True
                got = iter(got.all())
                _send(studio, other)
            return got if hasattr(got, "all") else _All(got)

    class _All(list):
        def all(self):
            return self

    with Late(pg_engine) as session:
        state = fk.overview(session, datetime.now(UTC))
    assert [film["film"] for film in state["films"]] == [FILM]


def test_the_present_fields_of_a_page(studio):
    page = delivery()["site_page"]
    fields = studio.get("/knowledge/page", params={"site_page": page}, headers=KEY).json()
    assert (fields["name"], fields["country"], fields["card"]) == (
        "Sample Hill",
        "Norway",
        None,
    )
    for wrong in ("https://ancientnerds.com/", page.replace("5a3b1e00", "00000000")):
        assert (
            studio.get("/knowledge/page", params={"site_page": wrong}, headers=KEY).status_code
            == 404
        )
