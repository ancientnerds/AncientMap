# SPDX-License-Identifier: AGPL-3.0-only
"""Visitor cards need no per-card requests or private review fields."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import Response

from api.routes import radar


def _candidate(**updates):
    fields = {
        "id": "c",
        "source": "lyra",
        "display_name": "Candidate",
        "original_name": None,
        "aliases": [],
        "country": None,
        "site_type": None,
        "period_start": None,
        "period_end": None,
        "period_name": None,
        "enrichment_status": "enriched",
        "computed_score": 70,
        "mention_count": 1,
        "lat": None,
        "lon": None,
        "top_news_category": None,
        "is_speculative": True,
        "speculative_tag": "giants",
        "unique_videos": 0,
        "unique_channels": 0,
        "last_mentioned": None,
        "created_at": None,
        "thumbnail_url": "thumb",
        "latest_screenshot_url": "screen",
        "wikipedia_url": "https://en.wikipedia.org/wiki/C",
        "wikidata_id": "Q17",
        "description": "A" * 500,
        "avg_significance": 7.65,
        "confidence": "high",
        "data_sources": ["wikidata", "wikipedia", "ai_research"],
        "enrichment_data": {"review": "secret", "identification": {"reasoning": "secret"}},
        "review_version": "secret",
        "source_url": "secret",
        "review": "secret",
    }
    fields.update(updates)
    return SimpleNamespace(**fields, _mapping=fields)


def test_index_projects_only_public_card_fields_in_one_batch(monkeypatch):
    db = MagicMock()
    db.execute.return_value.scalar_one.return_value = 41
    db.execute.return_value.fetchall.side_effect = [[_candidate(id=str(i)) for i in range(120)], []]
    monkeypatch.setattr(radar, "cache_get", MagicMock(return_value=None))
    monkeypatch.setattr(radar, "cache_set", MagicMock())
    items = radar.get_index(Response(), db)["items"]
    assert len(items) == 120
    assert db.execute.call_count == 4  # revision, local setting, candidates, publications
    assert str(db.execute.call_args_list[1].args[0]) == "SELECT set_config('jit', 'off', true)"
    assert "secret" not in str(items)
    card = items[0]
    assert card["source"] == "lyra" and card["wikidata_id"] == "Q17"
    assert card["description"] == "A" * 280
    assert card["thumbnail_url"] == "thumb" and card["screenshot_url"] == "screen"
    assert card["wikipedia_url"] == "https://en.wikipedia.org/wiki/C"
    assert card["is_speculative"] and card["speculative_tag"] == "giants"
    assert card["avg_significance"] == 7.7 and card["confidence"] == "high"
    assert card["data_sources"] == ["wikidata", "wikipedia", "ai_research"]
    assert not {"review_version", "enrichment_data", "videos", "facts", "evidence"} & card.keys()


def test_index_cache_separates_old_format_and_hits_skip_expensive_sql(monkeypatch):
    db = MagicMock()
    db.execute.return_value.scalar_one.return_value = 41
    db.execute.return_value.fetchall.return_value = []
    cache = {}
    monkeypatch.setattr(radar, "cache_get", cache.get)
    monkeypatch.setattr(radar, "cache_set", lambda key, result, ttl: cache.update({key: result}))
    radar.get_index(Response(), db)
    assert db.execute.call_args_list[-2].args[1]["hide_speculative"] is False
    assert len(cache) == 1 and "radar:public:index:41" not in cache
    db.reset_mock()
    radar.get_index(Response(), db)
    assert db.execute.call_count == 1


def test_published_summary_preserves_approved_media_and_omits_story_details():
    site = {
        "id": "s",
        "name": "Approved",
        "source_id": "lyra",
        "country": None,
        "lat": 20,
        "lon": 30,
        "site_type": None,
        "period_name": None,
        "period_start": None,
        "period_end": None,
        "aliases": [],
        "videos": 1,
        "channels": 1,
        "category": "general",
        "latest": None,
        "published_at": None,
        "description": "B" * 500,
        "thumbnail_url": "approved",
        "screenshot_url": "verified",
        "avg_significance": 8,
        "source_url": "https://en.wikipedia.org/wiki/Approved",
        "evidence": [],
    }
    [item] = radar.summaries([], [site])
    assert item["description"] == "B" * 280 and item["thumbnail_url"] == "approved"
    assert item["wikipedia_url"] == site["source_url"] and item["screenshot_url"] == "verified"
    assert item["avg_significance"] == 8 and item["speculative_tag"] is None
    assert item["data_sources"] == ["lyra"] and item["wikidata_id"] is None
    assert not {"videos", "evidence", "facts"} & item.keys()


def test_invalid_badge_values_cannot_leak_arbitrary_text():
    [item] = radar.summaries([_candidate(confidence="secret", speculative_tag="secret")], [])
    assert item["confidence"] is None and item["speculative_tag"] is None
    assert item["is_speculative"] and "secret" not in str(item)


def test_globe_avoids_card_media_join_and_only_sets_jit_locally(monkeypatch):
    db = MagicMock()
    db.execute.return_value.scalar_one.return_value = 41
    db.execute.return_value.fetchall.return_value = []
    monkeypatch.setenv("RADAR_GLOBE_ENABLED", "1")
    radar.get_globe(Response(), db)
    assert db.execute.call_count == 3
    assert str(db.execute.call_args_list[1].args[0]) == "SELECT set_config('jit', 'off', true)"
    assert "screenshot_url" not in str(db.execute.call_args.args[0])
    db.commit.assert_not_called()
