"""YouTube → reviewed candidate → public globe. SQL fixtures require a disposable database."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Response

from api.routes import proposals, radar
from api.services.radar_feed import PUBLIC_RADAR


def test_rollback_switch_is_visible_to_pollers_and_preserves_audit_data(monkeypatch):
    db = MagicMock()
    db.execute.return_value.scalar_one.return_value = 10
    monkeypatch.setenv("RADAR_GLOBE_ENABLED", "0")
    assert radar.get_revision(Response(), db) == {"revision": "10", "globe_enabled": False}
    assert radar.get_globe(Response(), db)["sites"] == []
    assert db.execute.call_count == 2
    db.commit.assert_not_called()


def test_zero_and_unknown_are_distinct_and_repeat_is_idempotent():
    evidence = {
        "video_id": "v",
        "channel_name": "C",
        "timestamp_seconds": 0,
        "facts": ["a"],
        "verified": True,
        "news_id": 1,
    }
    result = radar.evidence_refs(
        [evidence, evidence, dict(evidence, timestamp_seconds=None, news_id=2)]
    )
    assert len(result) == 2
    assert result[0]["verified"] and result[0]["deep_url"].endswith("&t=0s")
    assert result[1]["verified"] is False
    assert result[0]["event_id"] != result[1]["event_id"]


def test_no_public_rejections_or_disputed_coordinates():
    assert "uc.enrichment_status IN ('enriched', 'promoted')" in PUBLIC_RADAR
    assert radar.public_position(
        {"lat": 42, "lon": 10, "location_hold": True, "country": "Italy"}
    ) == (
        None,
        None,
        True,
    )
    assert radar.public_position({"lat": None, "lon": None, "country": None}) == (None, None, False)
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = None
    with pytest.raises(HTTPException) as error:
        radar.get_radar_item("00000000-0000-0000-0000-000000000001", Response(), db, None)
    assert error.value.status_code == 404
    assert str(db.execute.call_args_list[0].args[0]) == "SELECT set_config('jit', 'off', true)"
    assert PUBLIC_RADAR in str(db.execute.call_args_list[1].args[0])
    assert db.execute.call_args_list[1].args[1]["min_mentions"] == 0


def test_geodesic_radius_and_batch_proof():
    db = MagicMock()
    radar._find_nearest_an_sites_batch(db, [{"id": "a", "lat": 80, "lon": 179.99}])
    sql = str(db.execute.call_args.args[0])
    assert "ST_DWithin" in sql and "geography" in sql
    db.reset_mock()
    rows = [MagicMock(id=str(i), _total=500, aliases=[], corpus_kinds="") for i in range(500)]
    db.execute.return_value.fetchall.side_effect = [rows, [], []]
    assert len(proposals.list_proposals("review", 500, 0, None, db)["items"]) == 500
    assert db.execute.call_count == 3


def test_migration_seeds_exactly_the_review_set():
    sql = Path("migrations/0032_radar_publication.sql").read_text()
    import re

    assert len(set(re.findall(r"\('([a-f0-9-]{36})'\)", sql))) == 94
    assert "radar_verified" in sql and "radar_publications" in sql


def test_all_publishing_images_include_the_country_polygons():
    for name in ("Dockerfile", "Dockerfile.lyra"):
        assert "COPY data/boundaries/countries.geojson ./data/boundaries/" in Path(name).read_text()
    assert "!data/boundaries/countries.geojson" in Path(".dockerignore").read_text()
