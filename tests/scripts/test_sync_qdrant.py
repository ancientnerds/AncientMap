"""A failed lookup, restore or cleanup must not look like a successful sync."""

import sys
from unittest.mock import Mock

import httpx
import pytest

from scripts import sync_qdrant as sync


@pytest.fixture
def api(monkeypatch):
    client = Mock()
    monkeypatch.setattr(sync, "httpx", client)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    monkeypatch.setattr(sys, "argv", ["sync_qdrant.py", "--collections", "news"])
    return client


def response(status=200, **result):
    return httpx.Response(
        status, json={"result": result}, request=httpx.Request("GET", "http://localhost")
    )


def test_source_and_destination_must_be_distinct(api, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["sync_qdrant.py", "--prod-port", "6333"])
    with pytest.raises(SystemExit) as exc:
        sync.main()
    assert exc.value.code == 2
    api.get.assert_not_called()
    api.delete.assert_not_called()


def test_only_missing_collections_are_absent(api):
    api.get.side_effect = [response(404), response(500), httpx.ReadTimeout("offline")]
    assert sync.get_collection_info("local", "news") is None
    with pytest.raises(httpx.HTTPStatusError):
        sync.get_collection_info("local", "news")
    with pytest.raises(httpx.ReadTimeout):
        sync.get_collection_info("local", "news")


def test_failed_delete_stops_before_upload(api, tmp_path):
    api.delete.return_value = response(500)
    snapshot = tmp_path / "news.snapshot"
    snapshot.write_bytes(b"snapshot")
    with pytest.raises(httpx.HTTPStatusError):
        sync.restore_snapshot("local", "news", str(snapshot))
    api.post.assert_not_called()


def test_missing_requested_source_is_a_failed_sync(api, capsys):
    api.get.side_effect = [
        response(collections=[]),
        response(collections=[]),
        response(404),
        response(404),
    ]
    with pytest.raises(SystemExit) as exc:
        sync.main()
    assert exc.value.code == 1
    assert "Sync complete" not in capsys.readouterr().out
    api.delete.assert_not_called()


def test_missing_snapshot_file_cannot_delete_the_existing_collection(api, tmp_path):
    with pytest.raises(FileNotFoundError):
        sync.restore_snapshot("local", "news", str(tmp_path / "missing.snapshot"))
    api.delete.assert_not_called()


def test_empty_snapshot_cannot_delete_the_existing_collection(api, tmp_path):
    snapshot = tmp_path / "empty.snapshot"
    snapshot.touch()
    with pytest.raises(ValueError, match="empty"):
        sync.restore_snapshot("local", "news", str(snapshot))
    api.delete.assert_not_called()


@pytest.mark.parametrize("failure", ["restore", "cleanup", "verify", None])
def test_only_a_verified_restore_with_cleanup_reports_success(
    api, tmp_path, monkeypatch, capsys, failure
):
    collections = response(collections=[{"name": "news"}])
    info = response(points_count=2)
    api.get.side_effect = [
        collections,
        response(collections=[]),
        info,
        response(404),
        response(404) if failure == "verify" else info,
    ]
    api.delete.side_effect = [response(404), response(500 if failure == "cleanup" else 200)]
    api.post.return_value = response(500 if failure == "restore" else 200)
    snapshot = tmp_path / "news.snapshot"
    snapshot.write_bytes(b"snapshot")
    monkeypatch.setattr(sync, "create_snapshot", lambda *_: "news.snapshot")
    monkeypatch.setattr(sync, "download_snapshot", lambda *_: str(snapshot))
    if failure:
        with pytest.raises(SystemExit) as exc:
            sync.main()
        assert exc.value.code == 1
        assert "Sync complete" not in capsys.readouterr().out
    else:
        sync.main()
        assert "Sync complete" in capsys.readouterr().out
    assert api.delete.call_count == 2
