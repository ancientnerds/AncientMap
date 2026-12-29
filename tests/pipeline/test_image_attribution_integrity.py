# SPDX-License-Identifier: AGPL-3.0-only
"""Unresolved Wikimedia files must not acquire another picture's credit."""

from unittest.mock import Mock

import pytest

from pipeline import image_attribution_backfill as attribution
from pipeline import wiki_thumbs
from tests.fake_sql import RecordingSession


def _reply(monkeypatch, payload):
    response = Mock()
    response.json.return_value = payload
    monkeypatch.setattr(attribution._http_client, "get", Mock(return_value=response))


def test_all_aliases_of_one_canonical_page_receive_its_metadata(monkeypatch):
    title = "File:Old_name.jpg"
    canonical = "File:Current name.jpg"
    query = {
        "normalized": [{"from": title, "to": "File:Old name.jpg"}],
        "redirects": [{"from": "File:Old name.jpg", "to": canonical}],
        "pages": {"1": {"title": canonical, "imageinfo": [{"width": 20, "height": 10}]}},
    }
    _reply(monkeypatch, {"query": query})
    result = attribution.fetch_batch([title, canonical])
    assert result[title] == result[canonical]
    assert result[title]["commons_page_url"] == attribution.commons_page_url_for(canonical)


def test_api_error_is_not_a_title_miss(monkeypatch):
    _reply(monkeypatch, {"error": {"code": "maxlag"}})
    with pytest.raises(ValueError, match="maxlag"):
        attribution.fetch_batch(["File:Photo.jpg"])


@pytest.fixture
def batch(monkeypatch, tmp_path):
    candidates = [(1, "aaaaaaaa", "Photo.webp"), (2, "bbbbbbbb", "Photo.webp")]
    monkeypatch.setattr(attribution, "load_candidates", lambda limit: candidates)
    monkeypatch.setattr(attribution, "HERO_DIR", tmp_path)
    monkeypatch.setattr(attribution.time, "sleep", lambda delay: None)
    apply = Mock(return_value=2)
    monkeypatch.setattr(attribution, "apply_batch", apply)
    return apply


def test_two_sites_sharing_one_file_are_resolved_in_the_same_round(batch, monkeypatch):
    meta = {"width": 80, "height": 40}
    fetch = Mock(
        side_effect=lambda titles: {title: meta for title in titles if title == "File:Photo.jpg"}
    )
    monkeypatch.setattr(attribution, "fetch_batch", fetch)
    attribution.run(None)
    fetch.assert_called_once_with(["File:Photo.jpg"])
    batch.assert_called_once_with({1: meta, 2: meta})


def test_failed_batch_waits_for_the_next_run_instead_of_guessing_an_extension(batch, monkeypatch):
    fetch = Mock(side_effect=TimeoutError("unavailable"))
    monkeypatch.setattr(attribution, "fetch_batch", fetch)
    attribution.run(None)
    fetch.assert_called_once_with(["File:Photo.jpg"])
    batch.assert_not_called()


def test_renamed_heroes_require_the_separate_visual_check(monkeypatch):
    session = RecordingSession()
    monkeypatch.setattr(attribution, "get_session", lambda: session)
    attribution.load_candidates(None)
    assert "filename <> 'hero.webp'" in session.statement_with("FROM wiki_images")


def test_missing_original_tree_must_not_prune_the_thumbnail_tree(tmp_path):
    copies = tmp_path / "thumbs"
    copies.mkdir()
    thumb = copies / "existing.webp"
    thumb.write_bytes(b"copy")
    with pytest.raises(FileNotFoundError):
        wiki_thumbs.sync(tmp_path / "missing", copies, workers=1)
    assert thumb.read_bytes() == b"copy"
