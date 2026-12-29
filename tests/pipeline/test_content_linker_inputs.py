# SPDX-License-Identifier: AGPL-3.0-only
"""Verify the collection before replacing existing site links."""

import json
from unittest.mock import Mock

import pytest

from pipeline import content_linker
from tests.fake_sql import RecordingSession


@pytest.fixture
def source(monkeypatch, tmp_path):
    session = RecordingSession()
    path = tmp_path / "source.json"
    config = {"type": "model", "file": path, "data_key": "models", "description": "Fixture"}
    monkeypatch.setattr(content_linker, "CONTENT_SOURCES", {"fixture": config})
    monkeypatch.setattr(content_linker, "get_session", lambda: session)
    return content_linker.ContentLinker(), path, session


@pytest.mark.parametrize("data", [{}, {"models": None}, {"models": {}}, {"models": [None]}])
def test_missing_or_malformed_collection_never_replaces_links(source, data):
    linker, path, session = source
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(RuntimeError, match="fixture"):
        linker.link_all()
    assert session.log == [] and session.commits == 0


@pytest.mark.parametrize("data", [[{"id": 1}], {"items": [{"id": 1}]}, {"models": [{"id": 1}]}])
def test_legacy_and_current_collections_are_processed(source, data, monkeypatch):
    linker, path, session = source
    path.write_text(json.dumps(data), encoding="utf-8")
    link = Mock(return_value=[])
    monkeypatch.setattr(linker, "_link_model", link)
    linker.link_all()
    link.assert_called_once_with(session, "fixture", {"id": 1}, "model")


def test_explicit_empty_collection_does_not_select_an_unrelated_field(source, monkeypatch):
    linker, path, session = source
    path.write_text('{"models": [], "items": [{"id": 1}]}', encoding="utf-8")
    link = Mock(return_value=[])
    monkeypatch.setattr(linker, "_link_model", link)
    linker.link_all()
    link.assert_not_called()
    assert session.commits == 1


def test_explicit_missing_source_and_unknown_type_are_errors(source):
    linker, _, session = source
    with pytest.raises(RuntimeError, match="fixture"):
        linker.link_all("model")
    with pytest.raises(ValueError):
        linker.link_all("typo")
    assert not session.log
