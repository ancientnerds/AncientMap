# SPDX-License-Identifier: AGPL-3.0-only
"""Layer conversion must distinguish missing inputs from measured zero features."""

import json
import sys
import zipfile

import geopandas as gpd
import pytest
from shapely.geometry import Point

from pipeline.geological_layers import process_ads_north_sea as ads
from pipeline.geological_layers import process_sturt_2013 as sturt


@pytest.fixture
def output(monkeypatch, tmp_path):
    for converter in (ads, sturt):
        monkeypatch.setattr(converter, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(converter, "RAW_DIR", tmp_path)
    path = tmp_path / "metadata.json"
    monkeypatch.setattr(sturt, "METADATA_PATH", path)
    return path


def test_static_layer_index_lists_only_available_files_and_preserves_time_slices(output):
    sturt.update_metadata({10000: 12})
    coverage = json.loads(output.read_text())["coverage"]
    (output.parent / "boreholes.geojson").write_text('{"features": []}')
    ads.generate_metadata()
    metadata = json.loads(output.read_text())
    assert set(metadata["layers"]) == {"boreholes", "sturt2013"}
    assert metadata["layers"]["boreholes"]["featureCount"] == 0
    assert set(metadata["sources"]) == {"sturt_2013", "unpathd_waters"}
    assert metadata["coverage"]["region"] == coverage["region"]


def test_temporal_layer_index_keeps_measured_zero_but_omits_missing_years(output):
    sturt.update_metadata({10000: 0, 500: 5})
    layer = json.loads(output.read_text())["layers"]["sturt2013"]
    assert layer["file"] == "sturt_2013_10000bp"
    assert [(s["year"], s["featureCount"]) for s in layer["timeSteps"]] == [(10000, 0), (500, 5)]
    assert layer["featureCount"] == 5


def test_missing_download_cannot_report_success_or_replace_a_good_index(output, monkeypatch):
    output.write_text("{}")
    monkeypatch.setattr(sys, "argv", ["ads", "--layer", "boreholes", "--no-download"])
    with pytest.raises(SystemExit) as error:
        ads.main()
    assert error.value.code != 0
    assert output.read_text() == "{}"


def test_partial_read_failure_cannot_be_turned_into_a_missing_time_step(tmp_path, monkeypatch):
    archive = tmp_path / "slices.zip"
    with zipfile.ZipFile(archive, "w") as data:
        data.writestr("coast_500bp.shp", b"")
        data.writestr("coast_1000bp.shp", b"")

    def read(path):
        if path.name == "coast_1000bp.shp":
            raise OSError("broken coastal layer")
        return gpd.GeoDataFrame(geometry=[Point(0, 0)], crs="EPSG:4326")

    monkeypatch.setattr(sturt, "read_shapefile", read)
    with pytest.raises(OSError, match="broken coastal layer"):
        sturt.process_per_slice_shapefiles([archive])


@pytest.mark.parametrize("source", ["ads", "sturt"])
def test_unknown_coordinates_must_not_be_exported_as_degrees(source, tmp_path, monkeypatch):
    shapefile = tmp_path / "coast.shp"
    archive = tmp_path / "coast.zip"
    with zipfile.ZipFile(archive, "w") as data:
        data.writestr(shapefile.name, b"")
    frame = gpd.GeoDataFrame(geometry=[Point(570000, 5150000)])
    monkeypatch.setattr(gpd, "read_file", lambda path: frame)
    with pytest.raises(ValueError, match="CRS"):
        if source == "ads":
            ads.convert_shapefile(archive, "boreholes")
        else:
            sturt.read_shapefile(shapefile)


def test_static_and_temporal_layers_use_the_same_wgs84_conversion(tmp_path, monkeypatch):
    archive = tmp_path / "coast.zip"
    with zipfile.ZipFile(archive, "w") as data:
        data.writestr("coast_500bp.shp", b"")
    frame = gpd.GeoDataFrame(
        {"name": ["valid", "missing"]}, geometry=[Point(111319.49, 0), None], crs="EPSG:3857"
    )
    monkeypatch.setattr(gpd, "read_file", lambda path: frame)
    static = ads.convert_shapefile(archive, "boreholes")
    assert sturt.process_per_slice_shapefiles([archive]) == {500: static}
    [feature] = static["features"]
    assert feature["geometry"]["coordinates"] == pytest.approx([1.0, 0.0])
    assert feature["properties"] == {}
