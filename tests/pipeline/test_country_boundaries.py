# SPDX-License-Identifier: AGPL-3.0-only
"""Boundaries that did not load completely must not answer "this point lies in no country"."""

import json
import sys
import urllib.request
from io import BytesIO
from pathlib import Path

import pytest

from pipeline.lyra import radar_policy
from pipeline.utils import country_lookup

LFS_POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 14643643\n"


def _square(west, name="Italy", **changes):
    ring = [[west, 40], [west + 5, 40], [west + 5, 45], [west, 45], [west, 40]]
    geometry = {"type": "Polygon", "coordinates": [ring]}
    return {"properties": {"name": name}, "geometry": geometry, **changes}


def _collection(*features):
    return json.dumps({"type": "FeatureCollection", "features": list(features)})


@pytest.fixture(params=[True, False], ids=["shapely", "ray casting"])
def boundaries(request, monkeypatch, tmp_path):
    """The API image has shapely, the Lyra image does not."""
    if request.param and not country_lookup.SHAPELY_AVAILABLE:
        pytest.skip("shapely is not installed")
    path = tmp_path / "countries.geojson"
    monkeypatch.setattr(country_lookup, "SHAPELY_AVAILABLE", request.param)
    monkeypatch.setattr(country_lookup, "COUNTRIES_FILE", path)
    monkeypatch.setattr(country_lookup, "_lookup_instance", None)
    country_lookup.lookup_country.cache_clear()
    yield path
    country_lookup.lookup_country.cache_clear()


BROKEN = {
    "missing": None,
    "LFS pointer": LFS_POINTER,
    "truncated": _collection(_square(10))[:-20],
    "no features": _collection(),
    "other document": "{}",
    "no geometry": _collection(_square(10), _square(20, "Greece", geometry=None)),
    "empty geometry": _collection(
        _square(10), _square(20, "Greece", geometry={"type": "Polygon", "coordinates": []})
    ),
    "no name": _collection(_square(10), _square(20, "Greece", properties={})),
}


@pytest.mark.parametrize("contents", BROKEN.values(), ids=BROKEN)
def test_incomplete_boundaries_are_an_error_on_every_lookup(boundaries, contents):
    if contents is not None:
        boundaries.write_text(contents, encoding="utf-8")
    for _ in range(2):
        with pytest.raises((OSError, ValueError, KeyError)):
            country_lookup.lookup_country(42, 12)


def test_a_later_lookup_reads_the_repaired_file(boundaries):
    with pytest.raises(FileNotFoundError, match="--download"):
        country_lookup.lookup_country(42, 12)
    boundaries.write_text(_collection(_square(10), _square(20, "Greece")), encoding="utf-8")
    assert country_lookup.lookup_country(42, 12) == "Italy"
    assert country_lookup.lookup_country(42, 22) == "Greece"
    # A real miss stays None.
    assert country_lookup.lookup_country(0, 0) is None


def test_the_radar_treats_missing_boundaries_as_insufficient_evidence(boundaries):
    assert not radar_policy.location_conflict(42, 12, "Italy")
    assert not radar_policy.location_verified(42, 12, "Italy")


@pytest.fixture
def cli(monkeypatch, tmp_path):
    """Run one option of the command line against a boundary file that already exists."""
    path = tmp_path / "countries.geojson"
    path.write_text("previous", encoding="utf-8")
    monkeypatch.setattr(country_lookup, "COUNTRIES_FILE", path)

    def run(option):
        monkeypatch.setattr(sys, "argv", ["country_lookup", option])
        country_lookup.main()

    return run


@pytest.fixture
def served(monkeypatch):
    """Answer every download with one body and record the addresses."""
    answer = {"body": _collection(_square(10)), "requests": []}

    def urlopen(url, timeout):
        answer["requests"].append(url)
        return BytesIO(answer["body"].encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return answer


def test_download_fetches_only_the_file_it_saves(cli, served):
    cli("--download")
    assert [url.rpartition("/")[2] for url in served["requests"]] == ["countries.geojson"]
    assert country_lookup.COUNTRIES_FILE.read_text(encoding="utf-8") == served["body"]


@pytest.mark.parametrize("body", ["<html>", "{}", _collection()])
def test_an_answer_without_countries_does_not_replace_the_boundaries(cli, served, body):
    served["body"] = body
    with pytest.raises(SystemExit, match="1"):
        cli("--download")
    assert country_lookup.COUNTRIES_FILE.read_text(encoding="utf-8") == "previous"


def test_a_failed_save_preserves_the_boundaries(cli, served, monkeypatch, tmp_path):
    def deny_replace(self, target):
        raise PermissionError("cannot replace")

    monkeypatch.setattr(Path, "replace", deny_replace)
    with pytest.raises(SystemExit, match="1"):
        cli("--download")
    assert list(tmp_path.iterdir()) == [country_lookup.COUNTRIES_FILE]
    assert country_lookup.COUNTRIES_FILE.read_text(encoding="utf-8") == "previous"


_CAPITALS = {
    41.9028: "Italy",
    51.5074: "United Kingdom",
    40.7128: "United States of America",
    35.6762: "Japan",
    31.2304: "China",
    -33.8688: "Australia",
}


def test_the_self_test_fails_with_its_first_wrong_country(cli, monkeypatch, capsys):
    monkeypatch.setattr(country_lookup, "lookup_country", lambda lat, lon: _CAPITALS[lat])
    cli("--test")
    assert "FAIL" not in capsys.readouterr().out
    wrong = {**_CAPITALS, 35.6762: None}
    monkeypatch.setattr(country_lookup, "lookup_country", lambda lat, lon: wrong[lat])
    with pytest.raises(SystemExit, match="1"):
        cli("--test")
    assert capsys.readouterr().out.count("FAIL") == 1
