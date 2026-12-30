"""Local Lyra evidence tests. No network, model or production database."""

import uuid
from unittest.mock import Mock

import pytest

from pipeline.database import NewsItem, UnifiedSite, UserContribution
from pipeline.lyra import site_matcher as matcher


def test_replaying_an_item_preserves_the_anchor_and_zero_second(monkeypatch):
    session = Mock()
    monkeypatch.setattr(matcher, "_lyra_contrib_cache", {})
    monkeypatch.setattr(matcher, "_extract_topic_metadata", lambda *_: {"country": "Greece"})
    for number, stamp in [(5, 0), (5, 0), (6, None)]:
        item = NewsItem(id=number, site_name_extracted="Agora", timestamp_seconds=stamp)
        matcher._upsert_lyra_suggestion(session, item)
        assert item.timestamp_seconds == stamp
    session.add.assert_called_once()
    c = session.add.call_args.args[0]
    assert c.enrichment_data["news_item_ids"] == [5, 6]
    assert c.enrichment_data["field_sources"]["country"] == "news_item:5"


def test_homonyms_are_not_merged_across_countries(monkeypatch):
    c = UserContribution(name="Agora", country="Greece", source="lyra", status="pending")
    monkeypatch.setattr(matcher, "_lyra_contrib_cache", {"agora": [c]})
    monkeypatch.setattr(matcher, "_extract_topic_metadata", lambda *_: {"country": "Turkey"})
    session = Mock()
    item = NewsItem(id=7, site_name_extracted="Agora", timestamp_seconds=0)
    matcher._upsert_lyra_suggestion(session, item)
    assert not c.enrichment_data
    assert c.country == "Greece"
    assert item.site_id is None
    assert session.add.call_args.args[0].country == "Turkey"


@pytest.mark.parametrize("lat,lon", [(0, 0), (0, None), (None, 0)])
def test_coordinates_are_atomic_and_zero_is_not_missing(lat, lon):
    c = UserContribution(name="Test", lat=lat, lon=lon)
    site = UnifiedSite(id=uuid.uuid4(), name="Test", lat=1, lon=2)
    matcher.fill_contrib_from_site(c, site)
    assert (c.lat, c.lon) == (lat, lon)


@pytest.mark.parametrize(
    "raw_data,qid",
    [
        ({"wikidata_id": "Q1000322"}, "Q1000322"),  # wikidata
        ({"wikidata": {"qid": "Q1260331", "country": "India"}}, "Q1260331"),  # lyra
        ({"wikidata": "Q1001370"}, "Q1001370"),  # topostext, osm_historic
        ({"wikidata": None}, None),
        ({"wikidata": {}}, None),
        ({"wikidata": "Q5908762;Q26617187"}, None),  # two items name no single one
        ({"wikidata": "https://commons.wikimedia.org/wiki/Category:Marienkirche_Putzkau"}, None),
        ({}, None),
        (None, None),
    ],
)
def test_the_wikidata_item_is_read_from_every_source_shape(raw_data, qid):
    c = UserContribution(name="Test")
    site = UnifiedSite(id=uuid.uuid4(), name="Test", country="Turkey", raw_data=raw_data)
    matcher.fill_contrib_from_site(c, site)
    assert c.wikidata_id == qid
    assert c.enrichment_data["matched_site_id"] == str(site.id)


def test_never_mix_fields_from_two_database_matches(monkeypatch):
    c = UserContribution(name="Test")
    first = UnifiedSite(id=uuid.uuid4(), name="Test", country="Turkey")
    second = UnifiedSite(id=uuid.uuid4(), name="Test", country="TÃ¼rkiye", description="Other")
    matcher.fill_contrib_from_site(c, first)
    matcher.fill_contrib_from_site(c, second)
    assert c.description is None
    assert c.enrichment_data["field_sources"]["country"] == f"site:{first.id}"
    assert c.enrichment_data["identity_conflict"]


@pytest.mark.parametrize(
    "placeholder",
    [None, "null", " None ", "'NULL'", " N/A ", "unknown", "undefined", "--", "—", "not specified"],
)
def test_placeholders_never_enter_a_site_search_or_alias(monkeypatch, placeholder):
    from pipeline.lyra import radar_policy, site_identifier, site_researcher

    session = Mock()
    assert radar_policy.site_name(placeholder) is None
    assert not radar_policy.duplicate_ids(
        [{"id": 1, "name": placeholder}, {"id": 2, "aliases": [placeholder]}]
    )
    assert not matcher._match_site_ids(session, placeholder)
    assert not matcher._is_same_name(placeholder, "Castell de Nulles")
    assert not site_identifier._fetch_db_candidates(session, placeholder)
    assert not site_identifier._store_wikidata_aliases(session, uuid.uuid4(), [placeholder], "Test")
    session.execute.assert_not_called()
    monkeypatch.setattr(
        site_researcher, "_pre_research", lambda *_: {"alternative_names": [placeholder]}
    )
    search = Mock(return_value={})
    monkeypatch.setattr(site_researcher, "_search_all_sources", search)
    site_researcher.research_site("Test", Mock(max_research_names=3), [], [])
    assert search.call_args.args[0] == ["Test"]
    assert radar_policy.site_name("Castell de Nulles") == "Castell de Nulles"
    assert radar_policy.site_name("Nullis-Grab") == "Nullis-Grab"


def test_failed_channel_is_distinct_from_no_new_videos(monkeypatch):
    from pipeline.lyra import transcript_fetcher

    channel = Mock(id="UC1")
    response = Mock()
    monkeypatch.setattr("pipeline.utils.http.fetch_with_retry", lambda *a, **k: response)
    response.json.return_value = {"items": []}
    assert transcript_fetcher.get_recent_videos(channel, 1, "unused") == []
    response.json.return_value = {"error": {"code": 403}}
    assert transcript_fetcher.get_recent_videos(channel, 1, "unused") is None
    response.json.side_effect = ValueError
    assert transcript_fetcher.get_recent_videos(channel, 1, "unused") is None


def test_prospector_links_include_second_zero():
    from pipeline.lyra.prospector.corpus import StoryUnit

    assert StoryUnit(1, "v", 0, "Text").locator.endswith("&t=0s")
    assert "&t=" not in StoryUnit(1, "v", None, "Text").locator


def test_same_name_in_two_video_topics_uses_its_own_timestamp():
    session = Mock()
    session.get.return_value.summary_json = {
        "key_topics": [
            {
                "timestamp_range": "00:00-00:30",
                "primary_site": {"name": "Agora", "country": "Greece"},
            },
            {
                "timestamp_range": "02:00-03:00",
                "primary_site": {"name": "Agora", "country": "Türkiye"},
            },
        ]
    }
    item = NewsItem(id=17, site_name_extracted="Agora", timestamp_range="02:00-03:00")
    assert matcher._extract_topic_metadata(session, item)["country"] == "Türkiye"
    item.timestamp_range = None
    assert matcher._extract_topic_metadata(session, item) == {"ambiguous": True}


def test_held_legacy_case_cannot_be_filled_from_a_new_story(monkeypatch):
    session = Mock()
    session.execute.return_value.scalar_one.return_value = True
    case = UserContribution(id=uuid.uuid4(), name="Agora", source="lyra", status="pending")
    monkeypatch.setattr(matcher, "_lyra_contrib_cache", {"agora": [case]})
    monkeypatch.setattr(matcher, "_extract_topic_metadata", lambda *_: {"country": "Greece"})
    matcher._upsert_lyra_suggestion(session, NewsItem(id=17, site_name_extracted="Agora"))
    assert case.country is None and not case.enrichment_data


def test_prospector_only_joins_anchored_items():
    from pipeline.lyra.prospector import extract_radar

    session = Mock()
    session.execute.return_value.fetchall.return_value = []
    assert extract_radar.load_radar_units(session) == []
    query = " ".join(str(c.args[0]) for c in session.execute.call_args_list)
    assert "news_item_ids" in query
    assert "site_name_extracted" not in query
    assert "radar_location_holds" in query


@pytest.mark.parametrize("old_status", ["approved", "merged", "rejected"])
def test_reprocessing_does_not_replace_reviewed_proposal_fields(monkeypatch, old_status):
    from types import SimpleNamespace

    from pipeline.lyra.prospector import propose

    session = Mock()
    proposal_id = uuid.uuid4()
    monkeypatch.setattr(propose, "_find_existing", lambda *a, **k: proposal_id)
    session.execute.return_value.scalar.return_value = "agora"
    session.execute.return_value.fetchone.return_value = SimpleNamespace(
        name_key="agora",
        country="Greece",
        status=old_status,
        contribution_id=None,
        wikidata_qid=None,
        enwiki_title=None,
        lat=38,
        lon=23,
    )
    assert (
        propose.upsert_proposal(
            session,
            name="Agora",
            place_class="site",
            res=None,
            verdict=None,
            country_in_text="Greece",
            period_phrase=None,
        )
        == proposal_id
    )
    assert not any(
        "UPDATE site_proposals" in str(c.args[0]) for c in session.execute.call_args_list
    )


def test_diagnostic_is_read_only_and_compares_only_public_settings():
    from pipeline.lyra.config import LyraSettings
    from pipeline.lyra.radar_monitor import report

    session = Mock()
    session.execute.return_value.mappings.return_value.all.return_value = []
    diagnostic = report(
        session, LyraSettings(max_identifications_per_cycle=8, youtube_api_key="not-for-print")
    )
    statements = [str(c.args[0]).lower() for c in session.execute.call_args_list]
    assert statements[0].endswith("read only")
    assert all("update " not in q and "insert " not in q and "delete " not in q for q in statements)
    assert "radar_visible_evidence" in statements[1]
    assert "not-for-print" not in str(diagnostic)
    assert diagnostic["settings"]["max_identifications_per_cycle"] == {
        "default": 20,
        "effective": 8,
    }
