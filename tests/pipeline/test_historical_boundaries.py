# SPDX-License-Identifier: AGPL-3.0-only
"""A broken boundary is not evidence that a site belonged to no empire."""

import json
import sys

import pytest

from pipeline.historical_boundaries import process_cliopatria as cli
from pipeline.historical_boundaries import tagger

SQUARE = {"type": "Polygon", "coordinates": [[[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]]}


@pytest.fixture
def empire(tmp_path, monkeypatch):
    monkeypatch.setattr(tagger, "HISTORICAL_DIR", tmp_path)
    monkeypatch.setattr(tagger, "_empire_cache", None)
    monkeypatch.setattr(tagger, "_geojson_cache", {})
    directory = tmp_path / "roman"
    directory.mkdir()
    metadata = {"id": "roman", "startYear": -1, "endYear": 1, "years": [-1, 0, 1], "peakYear": 0}
    (directory / "metadata.json").write_text(json.dumps(metadata))
    for year in metadata["years"]:
        (directory / f"{year}.geojson").write_text(json.dumps({"features": [{"geometry": SQUARE}]}))
    return directory


def test_tagger_preserves_zero_coordinates_inclusive_dates_and_undated_peak(empire):
    for year in (-1, 0, 1, None):
        assert tagger.tag_site(0, 0, year) == ["roman"]
    for year in (-2, 2):
        assert tagger.tag_site(0, 0, year) == []
    assert tagger.tag_site(2, 2, 0) == []


@pytest.mark.parametrize("filename", ["metadata.json", "0.geojson"])
def test_missing_boundary_files_cannot_silently_remove_card_affiliations(empire, filename):
    (empire / filename).unlink()
    with pytest.raises(FileNotFoundError, match=filename):
        tagger.tag_site(0, 0, 0)


@pytest.mark.parametrize("missing", ["startYear", "endYear", "peakYear", "years"])
def test_missing_dates_are_not_year_zero_or_an_arbitrary_snapshot(empire, missing):
    path = empire / "metadata.json"
    metadata = json.loads(path.read_text())
    del metadata[missing]
    path.write_text(json.dumps(metadata))
    with pytest.raises(KeyError, match=missing):
        tagger.tag_site(0, 0, None if missing == "peakYear" else 0)


def test_invalid_snapshot_cannot_look_like_a_spatial_miss(empire):
    (empire / "0.geojson").write_text("{}")
    with pytest.raises(KeyError, match="features"):
        tagger.tag_site(0, 0, 0)


@pytest.mark.parametrize("data", [{"features": []}, {"features": [{"geometry": None}]}])
def test_missing_geometry_cannot_look_like_a_spatial_miss(empire, data):
    (empire / "0.geojson").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        tagger.tag_site(0, 0, 0)


def test_missing_boundary_directory_cannot_look_like_a_spatial_miss(tmp_path, monkeypatch):
    monkeypatch.setattr(tagger, "HISTORICAL_DIR", tmp_path / "missing")
    monkeypatch.setattr(tagger, "_empire_cache", None)
    with pytest.raises(FileNotFoundError):
        tagger.tag_site(0, 0, 0)


def test_missing_empire_directory_cannot_silently_remove_a_listed_empire(empire):
    catalog = {"empires": {"Mediterranean": [{"id": "roman"}, {"id": "greek"}]}}
    (empire.parent / "metadata.json").write_text(json.dumps(catalog))
    with pytest.raises(FileNotFoundError, match="greek"):
        tagger.tag_site(0, 0, 0)


@pytest.mark.parametrize("geometry", [None, {"type": "Polygon", "coordinates": []}])
def test_unusable_boundaries_do_not_get_a_centroid_at_zero(geometry):
    with pytest.raises(ValueError, match="geometry"):
        cli.merge_features_to_geojson([{"geometry": geometry}], "roman", 0)


def test_centroid_may_actually_be_zero():
    assert cli.calculate_centroid(SQUARE) == (0, 0)


def test_peak_is_reported_only_for_the_contiguous_era(tmp_path, monkeypatch):
    messages = []
    monkeypatch.setattr(cli.logger, "info", messages.append)
    data = {
        "features": [
            {"geometry": SQUARE, "properties": {"Name": "Roman", "FromYear": year, "Area": area}}
            for year, area in [(-40, 4), (0, 8), (1800, 80)]
        ]
    }
    meta = cli.process_empire(data, "roman", tmp_path)
    assert meta["peakYear"] == 0
    assert [m for m in messages if "Peak extent" in m] == ["  Peak extent: 0 (8 km²)"]


def test_missing_area_is_not_a_measured_zero_or_a_partial_total(tmp_path):
    features = [
        {"geometry": SQUARE, "properties": {"Name": "Roman", "FromYear": 0, "Area": 0}},
        {"geometry": SQUARE, "properties": {"Name": "Roman", "FromYear": 1, "Area": 20}},
        {"geometry": SQUARE, "properties": {"Name": "Roman", "FromYear": 1}},
    ]
    meta = cli.process_empire({"features": features}, "roman", tmp_path)
    assert meta["areaByYear"] == {"0": 0}
    assert meta["peakYear"] == 1  # With no positive total, use the snapshot with most features.
    assert "peakArea" not in meta
    snapshot = json.loads((tmp_path / "roman" / "1.geojson").read_text())
    assert [f["properties"]["area_km2"] for f in snapshot["features"]] == [20, None]


def test_incomplete_measurement_cannot_outweigh_a_complete_snapshot(tmp_path):
    data = {
        "features": [
            {"geometry": SQUARE, "properties": {"Name": "Roman", "FromYear": year, "Area": area}}
            for year, area in [(0, 40), (1, 80), (1, None)]
        ]
    }
    meta = cli.process_empire(data, "roman", tmp_path)
    assert (meta["peakYear"], meta["peakArea"]) == (0, 40)


def test_cli_refuses_missing_source_data_before_claiming_success(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "CLIOPATRIA_GEOJSON_PATH", tmp_path / "missing.geojson")
    monkeypatch.setattr(sys, "argv", ["cli", "--no-download", "--output", str(tmp_path)])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code != 0


def test_no_matches_cannot_replace_the_existing_timeline(monkeypatch, tmp_path):
    catalog = tmp_path / "metadata.json"
    catalog.write_text("{}")
    monkeypatch.setattr(cli, "load_cliopatria", lambda: {"features": []})
    monkeypatch.setattr(sys, "argv", ["cli", "--empire", "roman", "--output", str(tmp_path)])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code != 0
    assert catalog.read_text() == "{}"


def test_single_empire_refresh_preserves_other_empires_in_timeline(monkeypatch, tmp_path):
    def polity(name, year):
        return {
            "properties": {"Name": name, "FromYear": year, "Area": 12},
            "geometry": SQUARE,
        }

    data = {"features": [polity("Akkadian Empire", -2300), polity("Roman Republic", -50)]}
    monkeypatch.setattr(cli, "load_cliopatria", lambda: data)
    for empire_id in ("akkadian", "roman"):
        monkeypatch.setattr(sys, "argv", ["cli", "--empire", empire_id, "--output", str(tmp_path)])
        cli.main()
    combined = json.loads((tmp_path / "metadata.json").read_text())
    assert combined["totalEmpires"] == 2
    assert {e["id"] for region in combined["empires"].values() for e in region} == {
        "akkadian",
        "roman",
    }
