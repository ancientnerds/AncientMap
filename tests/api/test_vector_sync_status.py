# SPDX-License-Identifier: AGPL-3.0-only
"""Reindex status reflects the active source rows and the latest run on either API."""

import asyncio
import json
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.routes import vector_sync as vs
from api.services import lyra_embeddings
from pipeline.database import VectorSyncState
from tests.fake_sql import RecordingSession


@pytest.fixture
def status(monkeypatch):
    db = RecordingSession(
        {
            "SELECT COUNT(*)": [(3,)],
            "FROM vector_sync_state": [
                SimpleNamespace(
                    last_completed_at=datetime(2026, 12, 12, 3, 5),
                    last_duration_seconds=300,
                    last_result="success",
                )
            ],
        }
    )
    client = SimpleNamespace(
        get_collections=lambda: SimpleNamespace(collections=[SimpleNamespace(name="sites")]),
        get_collection=lambda name: SimpleNamespace(points_count=3),
    )
    monkeypatch.setattr(vs, "get_session", lambda: db)
    monkeypatch.setattr(vs, "_reindex_state", dict.fromkeys(vs._reindex_state))
    monkeypatch.setattr(lyra_embeddings, "get_qdrant_client", lambda: client)
    return db, client


async def test_status_counts_the_same_sites_as_the_index_builder(status):
    db, _ = status
    result = await vs.vector_sync_status()
    sql = db.statement_with("FROM unified_sites")
    assert "source_id" not in sql
    assert "LENGTH(us.description) > 20" in sql
    assert "us.scope_status IS DISTINCT FROM 'retired'" in sql
    assert result["collections"]["sites"]["delta"] == 0


async def test_counting_all_indexable_sites_does_not_block_the_api_loop(status, monkeypatch):
    db, _ = status
    loop_thread = threading.get_ident()

    def db_session():
        assert threading.get_ident() != loop_thread
        return db

    monkeypatch.setattr(vs, "get_session", db_session)
    await vs.vector_sync_status()


async def test_status_picks_up_the_last_run_of_the_other_instance(status):
    db, _ = status
    info = (await vs.vector_sync_status())["reindex"]
    assert info["last_completed_at"] == "2026-12-12T03:05:00Z"
    assert info["last_duration_seconds"] == 300
    assert info["last_result"] == "success"
    assert "ORDER BY last_completed_at DESC" in db.statement_with("FROM vector_sync_state")


@pytest.mark.parametrize(
    "old_result", ["failed (exit 1): private details", "error: private details"]
)
async def test_old_diagnostics_are_not_served_by_the_public_status_route(status, old_result):
    db, _ = status
    db.answers["FROM vector_sync_state"][0].last_result = old_result
    info = (await vs.vector_sync_status())["reindex"]
    assert info["last_result"] == old_result.partition(":")[0]


async def test_collection_transport_errors_are_offline_and_have_no_deltas(status, caplog):
    _, client = status

    def offline(name):
        raise ConnectionError("Qdrant down")

    client.get_collection = offline
    result = await vs.vector_sync_status()
    assert result["qdrant_available"] is False
    assert result["collections"]["sites"]["delta"] is None
    assert "ConnectionError" in caplog.text


async def test_absent_collections_are_real_zeroes_when_the_server_is_available(status):
    _, client = status
    queried = []

    def count(name):
        queried.append(name)
        return SimpleNamespace(points_count=3)

    client.get_collection = count
    result = await vs.vector_sync_status()
    assert queried == ["sites"]
    assert result["qdrant_available"] is True
    assert result["collections"]["news"]["qdrant_count"] == 0
    assert result["collections"]["news"]["delta"] == 3


async def test_bad_boundary_metadata_is_not_reported_as_zero_empires(status, monkeypatch):
    original = Path.read_text

    def broken(path, *args, **kwargs):
        if path.name == "metadata.json":
            return '{"empires":'
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", broken)
    with pytest.raises(json.JSONDecodeError):
        await vs.vector_sync_status()


@pytest.mark.parametrize("cancelled", [True, False])
async def test_a_failed_or_cancelled_job_cannot_publish_the_previous_success(
    monkeypatch, cancelled
):
    db = RecordingSession()
    state = {"collection": "all", "last_result": "success", "last_duration_seconds": 25}
    monkeypatch.setattr(vs, "_reindex_state", state)
    monkeypatch.setattr(vs, "get_session", lambda: db)
    process = SimpleNamespace(
        returncode=1,
        communicate=AsyncMock(
            side_effect=asyncio.CancelledError if cancelled else None,
            return_value=(b"", b"private diagnostic " * 40),
        ),
    )
    monkeypatch.setattr(vs.asyncio, "create_subprocess_exec", AsyncMock(return_value=process))
    run = vs._run_reindex_sequence([["index"]], SimpleNamespace(release=lambda: None))
    if cancelled:
        with pytest.raises(asyncio.CancelledError):
            await run
    else:
        await run
    [(sql, params)] = db.log
    assert "INSERT INTO vector_sync_state" in sql
    assert params["res"] != "success"
    assert len(params["res"]) <= VectorSyncState.__table__.c.last_result.type.length
    assert "private diagnostic" not in params["res"]
    assert params["res"] == state["last_result"]
