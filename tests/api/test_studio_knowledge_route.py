# SPDX-License-Identifier: AGPL-3.0-only
"""Who may deliver film facts, how much, and what a failure of the index means."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import studio_knowledge
from tests.film_delivery import delivery

KEY = {"X-Internal-Key": "studio-key"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("STUDIO_KNOWLEDGE_KEY", "studio-key")
    monkeypatch.setattr(studio_knowledge, "_store", Mock(return_value={"film": "a-film"}))
    monkeypatch.setattr(studio_knowledge.film_fact_index, "sync", Mock())
    app = FastAPI()
    app.include_router(studio_knowledge.router)
    app.dependency_overrides[studio_knowledge.get_db] = lambda: None
    return TestClient(app)


@pytest.mark.parametrize("path", ["/knowledge", "/knowledge/page?site_page=x"])
@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong"}, {"X-Internal-Key": "ä"}])
def test_the_key_guards_every_address(client, path, headers):
    encoded = {name: value.encode("latin-1") for name, value in headers.items()}
    assert client.get(path, headers=encoded).status_code == 403


def test_a_delivery_without_the_key_is_not_even_read(client):
    assert client.post("/knowledge", content=b"no json", headers={}).status_code == 403
    studio_knowledge._store.assert_not_called()


def test_without_a_configured_key_nothing_is_open(client, monkeypatch):
    monkeypatch.delenv("STUDIO_KNOWLEDGE_KEY")
    assert client.post("/knowledge", json={}, headers={"X-Internal-Key": ""}).status_code == 503


def test_too_large_and_no_json(client):
    large = b"x" * (studio_knowledge.MAX_BYTES + 1)
    assert client.post("/knowledge", content=large, headers=KEY).status_code == 413
    for body in (b"no json", b"[]", b"\xff", b"[" * 200_000):
        answer = client.post("/knowledge", content=body, headers=KEY)
        assert answer.status_code == 422 and len(answer.json()["problems"]) == 1
    studio_knowledge._store.assert_not_called()


def test_a_refused_delivery_names_its_problems(client, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setenv("STUDIO_KNOWLEDGE_KEY", "studio-key")
    monkeypatch.setattr(studio_knowledge, "SessionLocal", Mock(side_effect=AssertionError))
    payload = delivery()
    payload["order"]["project"] = "other"
    answer = client.post("/knowledge", json=payload, headers=KEY)
    assert answer.status_code == 422
    assert answer.json() == {"problems": ["order.project is 'other', only 'an' belongs here"]}


def test_a_page_that_is_no_address_is_not_found(client):
    for page in ("https://[x", "https://ancientnerds.com／sites/norway/x-5a3b1e00", "x"):
        answer = client.get("/knowledge/page", params={"site_page": page}, headers=KEY)
        assert answer.status_code == 404


def test_the_address_of_the_contract_is_mounted(monkeypatch):
    from api.main import app

    monkeypatch.delenv("STUDIO_KNOWLEDGE_KEY", raising=False)
    assert TestClient(app).get("/api/studio/knowledge").status_code == 503


def test_a_stored_delivery_is_indexed_and_a_failed_index_is_no_failed_delivery(client):
    sync = studio_knowledge.film_fact_index.sync
    sync.side_effect = ConnectionError("no qdrant")
    assert client.post("/knowledge", json={}, headers=KEY).status_code == 200
    sync.assert_called_once_with("a-film")
    sync.reset_mock()
    assert client.post("/knowledge?dry_run=true", json={}, headers=KEY).status_code == 200
    sync.assert_not_called()


def test_an_unchanged_delivery_is_indexed_too(client):
    studio_knowledge._store.return_value = {"film": "a-film", "changed": False}
    assert client.post("/knowledge", json={}, headers=KEY).status_code == 200
    studio_knowledge.film_fact_index.sync.assert_called_once_with("a-film")


def test_the_state_says_what_the_index_really_holds(client, monkeypatch):
    def state(db, now):
        return {"totals": {}, "films": [{"film": "a"}, {"film": "b"}]}

    monkeypatch.setattr(studio_knowledge.film_knowledge, "overview", state)
    for held, each, total in (({"a": 3, "b": 0}, [3, 0], 3), (None, [None, None], None)):
        monkeypatch.setattr(studio_knowledge.film_fact_index, "counts", lambda films, h=held: h)
        got = client.get("/knowledge", headers=KEY).json()
        assert [film["indexed"] for film in got["films"]] == each
        assert got["totals"]["indexed"] == total
