# SPDX-License-Identifier: AGPL-3.0-only
"""The research index and its count hold exactly the public papers the site serves."""

import importlib.util
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from api.routes import vector_sync
from api.services import lyra_embeddings
from pipeline.research_html_renderer import PUBLIC_PAPER_WHERE
from tests.fake_sql import RecordingSession

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_lyra_index.py"


async def test_the_status_counts_public_papers(monkeypatch):
    db = RecordingSession({"SELECT COUNT(*)": [(3,)]})
    monkeypatch.setattr(vector_sync, "get_session", lambda: db)
    monkeypatch.setattr(lyra_embeddings, "get_qdrant_client", lambda: 1 / 0)
    await vector_sync.vector_sync_status()
    assert f"r WHERE {PUBLIC_PAPER_WHERE}" in db.statement_with("FROM research_requests")


def test_the_index_builder_reads_public_papers(monkeypatch):
    spec = importlib.util.spec_from_file_location("build_lyra_index_papers", SCRIPT)
    index = importlib.util.module_from_spec(spec)
    with patch("dotenv.load_dotenv", return_value=False):
        spec.loader.exec_module(index)
    db = RecordingSession()
    monkeypatch.setattr(index, "get_session", lambda: nullcontext(db))
    for name in ("ensure_collection", "create_payload_indexes"):
        monkeypatch.setattr(index, name, lambda *args: None)
    monkeypatch.setattr(index, "get_existing_hashes", lambda *args: {})
    index.index_research(client=None, embeddings=None, sparse_model=None)
    sql = db.statement_with("FROM research_requests")
    assert PUBLIC_PAPER_WHERE in sql
    assert "result_json IS NOT NULL" in sql
