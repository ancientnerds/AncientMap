# SPDX-License-Identifier: AGPL-3.0-only
"""A trial backfill must stay inside its selected source and row budget."""

import sys
from unittest.mock import Mock

import pytest

from pipeline import api_config
from pipeline import image_attribution_backfill as attribution
from pipeline import wiki_image_downloader as downloader
from pipeline import wikidata_name_backfill as names
from pipeline.site_images import batch_updater, megalithic_images
from pipeline.site_images import wikimedia_fallback as images
from tests.fake_sql import RecordingSession


def test_europeana_uses_the_documented_environment_setting(monkeypatch):
    monkeypatch.setattr(api_config, "load_config", lambda: {})
    monkeypatch.setenv("EUROPEANA_API_KEY", "example")
    assert api_config.get_europeana_api_key() == "example"


def test_sketchfab_prefers_config_and_can_remain_unset(monkeypatch):
    monkeypatch.setattr(api_config, "load_config", lambda: {})
    assert api_config.get_sketchfab_api_key() is None
    monkeypatch.setattr(
        api_config, "load_config", lambda: {"api_keys": {"sketchfab": {"api_key": "example"}}}
    )
    assert api_config.get_sketchfab_api_key() == "example"


def _sketchfab(session):
    from pipeline.site_images import sketchfab_images

    return sketchfab_images.get_sites_without_images(session, 0)


@pytest.mark.parametrize(
    "load",
    [
        lambda s: names.load_sites(s, 0, only_without=False),
        lambda s: images.get_sites_without_images(s, 0),
        lambda s: images.get_sites_without_images(s, 0, source_id="chosen"),
        _sketchfab,
        lambda s: megalithic_images.get_megalithic_sites_without_images(s, 0),
    ],
)
def test_zero_limit_reaches_the_selection_query(load):
    session = RecordingSession()
    load(session)
    [(sql, params)] = session.log
    assert "LIMIT :limit" in sql and params["limit"] == 0


@pytest.mark.parametrize("filters", [{"site_id": ""}, {"source_filter": ""}])
def test_empty_download_selector_cannot_trigger_all_sources(filters, monkeypatch):
    session = RecordingSession()
    monkeypatch.setattr(downloader, "get_session", lambda: session)
    with pytest.raises(ValueError):
        downloader.get_sites_to_process(**filters)
    assert session.log == []


def test_a_download_with_two_filters_respects_both(monkeypatch):
    session = RecordingSession()
    monkeypatch.setattr(downloader, "get_session", lambda: session)
    downloader.get_sites_to_process(site_id="example", source_filter="chosen")
    [(sql, params)] = session.log
    assert "id = :site_id" in sql and "source_id = :source" in sql
    assert params == {"site_id": "example", "source": "chosen"}


def test_attribution_zero_limit_selects_no_files(monkeypatch):
    session = RecordingSession()
    monkeypatch.setattr(attribution, "get_session", lambda: session)
    attribution.load_candidates(0)
    assert "LIMIT :limit" in session.statement_with("FROM wiki_images")
    assert session.log[0][1] == {"limit": 0}


def test_zero_limit_never_processes_hero_files(monkeypatch):
    monkeypatch.setattr(attribution, "_hero_rows", lambda: [{}])
    attribution.backfill_heroes(0)


def test_negative_limit_never_means_all_but_the_last_hero(monkeypatch):
    monkeypatch.setattr(attribution, "_hero_rows", lambda: [{}, {}])
    with pytest.raises(ValueError):
        attribution.backfill_heroes(-1)


def test_zero_sample_never_fetches_the_whole_qid_file(monkeypatch, tmp_path):
    qids = tmp_path / "ids.tsv"
    qids.write_text("Q42\tExample\n", encoding="utf-8")
    fetch = Mock(return_value=({}, 0))
    monkeypatch.setattr(names, "fetch_names", fetch)
    assert names.main(["--qids", str(qids), "--sample", "0"]) == 0
    fetch.assert_not_called()


def test_zero_row_name_load_closes_session(monkeypatch):
    session = RecordingSession()
    close = Mock()
    monkeypatch.setattr(session, "close", close)
    monkeypatch.setattr(names, "SessionLocal", lambda: session)
    assert names.main(["--limit", "0"]) == 0
    close.assert_called_once()


def test_batch_keeps_zero_limit(monkeypatch):
    run = Mock(return_value={"with_image": 5})
    monkeypatch.setattr(images, "run_wikimedia_fallback", run)
    batch_updater.run_commons_search(RecordingSession(), 0)
    assert run.call_args.kwargs["limit"] == 0


def test_zero_sample_never_turns_a_preview_into_a_write(monkeypatch):
    session = RecordingSession()
    run = Mock()
    monkeypatch.setattr(batch_updater, "get_session", lambda: session)
    monkeypatch.setattr(batch_updater, "run_all_sources", run)
    monkeypatch.setattr(sys, "argv", ["batch_updater", "--sample", "0", "--all"])
    batch_updater.main()
    run.assert_not_called()
    assert session.log[0][1] == {"count": 0}


def test_zero_sketchfab_limit_never_fetches_the_model_catalog(monkeypatch):
    from pipeline.site_images import sketchfab_images as models

    fetch = Mock(return_value=[])
    monkeypatch.setattr(models, "get_sketchfab_api_key", lambda: None)
    monkeypatch.setattr(models, "get_session", lambda: RecordingSession())
    monkeypatch.setattr(models, "get_stats", lambda session: {"sketchfab_images": 7})
    monkeypatch.setattr(models, "SEARCH_QUERIES", ["query"])
    monkeypatch.setattr(models, "HERITAGE_USERS", ["user"])
    monkeypatch.setattr(models, "fetch_models_for_query", fetch)
    monkeypatch.setattr(models, "fetch_user_models", fetch)
    assert models.match_sketchfab_to_sites(limit=0)["sites_processed"] == 0
    fetch.assert_not_called()


@pytest.fixture
def wiki(monkeypatch):
    session = RecordingSession()
    monkeypatch.setattr(images, "get_session", lambda: session)
    monkeypatch.setattr(images, "get_image_stats", lambda session: {})
    monkeypatch.setattr(images, "print_stats", lambda stats: None)
    fetch = Mock(return_value=[images.WikidataResult("Q42", "Sample", 1, 2, "f", "url")])
    monkeypatch.setattr(images, "fetch_wikidata_images", fetch)
    return session, fetch


def test_wikimedia_zero_limit_never_requests_data(wiki):
    _session, fetch = wiki
    images.run_wikimedia_fallback(limit=0)
    fetch.assert_not_called()


@pytest.mark.parametrize("source_id", ["chosen", ""])
def test_every_image_phase_respects_source_and_limit(wiki, source_id):
    session, _fetch = wiki
    images.run_wikimedia_fallback(limit=5, source_id=source_id)
    queries = [(sql, p) for sql, p in session.log if "FROM unified_sites" in sql]
    assert all("source_id = :source_id" in sql for sql, _ in queries)
    # Wikidata compares its items with every site of the source and cuts the matches instead.
    everything = images.DEFAULT_IMAGE_SITE_LIMIT
    assert [params for _, params in queries] == [
        {"limit": limit, "source_id": source_id} for limit in (5, everything, 5)
    ]


def test_completed_sites_reduce_the_budget_of_later_phases(wiki, monkeypatch):
    session, _fetch = wiki
    monkeypatch.setattr(images, "search_wikipedia_thumbnails", Mock(return_value=2))
    monkeypatch.setattr(images, "match_wikidata_to_sites", lambda *_, **__: ["first", "second"])
    store = Mock(return_value=0)
    monkeypatch.setattr(images, "update_site_thumbnails", store)
    images.run_wikimedia_fallback(limit=3)
    store.assert_called_once_with(session, ["first"])
    assert [params["limit"] for _, params in session.log] == [1]


@pytest.mark.parametrize(("lat", "lon"), [(0, 31), (51, 0)])
def test_georss_matches_sites_on_the_equator_or_prime_meridian(monkeypatch, lat, lon):
    session = RecordingSession({"FROM unified_sites": [("site", "42", "Sample", lat, lon)]})
    xml = (
        f"<rss><item><point>{lat} {lon}</point>"
        '<enclosure type="image/jpeg" url="thumbnail"/></item></rss>'
    )
    monkeypatch.setattr(megalithic_images, "fetch_georss", lambda lat, lon: xml)
    monkeypatch.setattr(megalithic_images.time, "sleep", lambda delay: None)
    update = Mock(return_value=True)
    monkeypatch.setattr(megalithic_images, "update_site_thumbnail", update)
    assert megalithic_images.fetch_images_for_megalithic_sites(session) == 1
    update.assert_called_once_with(session, "site", "thumbnail")
