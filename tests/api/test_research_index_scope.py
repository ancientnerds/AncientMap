# SPDX-License-Identifier: AGPL-3.0-only
"""The research index and its count hold exactly the public papers the site serves."""

import importlib.util
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, call, patch

import pytest

from api.routes import vector_sync
from api.services import lyra_embeddings
from pipeline.research_html_renderer import PUBLIC_PAPER_WHERE
from tests.fake_sql import RecordingSession

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_lyra_index.py"


def _builder():
    spec = importlib.util.spec_from_file_location("build_lyra_index_papers", SCRIPT)
    index = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", return_value=False):
        spec.loader.exec_module(index)
    return index


async def test_the_status_counts_public_papers_and_standing_film_facts(monkeypatch):
    db = RecordingSession({"SELECT COUNT(*)": [(3,)]})
    monkeypatch.setattr(vector_sync, "get_session", lambda: db)
    monkeypatch.setattr(lyra_embeddings, "get_qdrant_client", lambda: 1 / 0)
    status = await vector_sync.vector_sync_status()
    assert f"r WHERE {PUBLIC_PAPER_WHERE}" in db.statement_with("FROM research_requests")
    assert status["collections"]["film_facts"]["pg_count"] == 3
    counted = db.statement_with("FROM film_facts")
    assert "f.withdrawn_reason IS NULL AND k.withdrawn_reason IS NULL" in counted


@pytest.mark.parametrize("rebuild", [False, True])
def test_the_index_builder_brings_in_the_facts_of_our_films(monkeypatch, rebuild):
    index, client, sync = _builder(), Mock(), Mock()
    monkeypatch.setattr(index, "get_qdrant", lambda: client)
    monkeypatch.setattr(index, "get_embeddings", Mock())
    monkeypatch.setattr(index, "get_sparse_model", Mock())
    monkeypatch.setattr(index.film_fact_index, "sync", sync)
    command = ["build_lyra_index.py", "--collection", "film_facts", *["--rebuild"] * rebuild]
    monkeypatch.setattr(sys, "argv", command)
    index.main()
    sync.assert_called_once_with()
    assert client.delete_collection.call_args_list == [call("film_facts")] * rebuild


def test_the_index_builder_reads_public_papers(monkeypatch):
    index = _builder()
    db = RecordingSession()
    monkeypatch.setattr(index, "get_session", lambda: nullcontext(db))
    for name in ("ensure_collection", "create_payload_indexes"):
        monkeypatch.setattr(index, name, lambda *args: None)
    monkeypatch.setattr(index, "get_existing_hashes", lambda *args: {})
    index.index_research(client=None, embeddings=None, sparse_model=None)
    sql = db.statement_with("FROM research_requests")
    assert PUBLIC_PAPER_WHERE in sql
    assert "result_json IS NOT NULL" in sql
