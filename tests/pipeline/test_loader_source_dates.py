# SPDX-License-Identifier: AGPL-3.0-only
"""The loader hands the source's own dates to the one scope rule (D58) and to the map."""

import json
from unittest.mock import MagicMock

import pytest
from loguru import logger

from pipeline.unified_loader import SOURCE_CONFIG, UnifiedLoader


@pytest.fixture
def load(tmp_path):
    """Load one raw file through its real parser. Returns the written rows and the log."""

    def run(source_id, contents):
        config = SOURCE_CONFIG[source_id]
        folder = tmp_path / source_id
        folder.mkdir()
        (folder / config["file_pattern"]).write_text(contents, encoding="utf-8")
        loader = UnifiedLoader(skip_backup=True)
        loader.raw_dir = tmp_path
        rows, messages = [], []

        def insert(_session, batch):
            rows.extend(batch)
            return len(batch)

        loader._insert_batch = insert
        sink = logger.add(messages.append, format="{message}")
        try:
            loader._load_source(MagicMock(), source_id, config, 100)
        finally:
            logger.remove(sink)
        return {row["name"]: row for row in rows}, "".join(messages)

    return run


def _wreck(name, country, lat, lon, start, end):
    """The record OXREPShipwrecksIngester writes to shipwrecks_oxrep.json."""
    return {
        "id": f"oxrep_{name}",
        "name": name,
        "country": country,
        "lat": lat,
        "lon": lon,
        "date_sunk_start": start,
        "date_sunk_end": end,
    }


def test_a_wreck_keeps_its_dates_and_follows_the_scope_rule(load):
    wrecks = [
        _wreck("Antikythera", "Greece", 35.86, 23.31, -70, -60),
        _wreck("Open start", "Greece", 36.1, 23.2, None, 150),
        _wreck("Undated", "Greece", 36.2, 23.1, None, None),
        _wreck("Belitung", "Indonesia", -2.7, 107.6, 826, 850),
        _wreck("Byzantine", "Greece", 37.0, 26.5, 600, 625),
        _wreck("Crusader", "Israel", 32.5, 34.9, 1200, 1250),
        _wreck("Late", "Indonesia", -2.8, 107.7, 1600, 1625),
    ]
    rows, log = load("shipwrecks_oxrep", json.dumps({"shipwrecks": wrecks}))
    dates = {name: (row["period_start"], row["period_end"]) for name, row in rows.items()}
    assert dates == {
        "Antikythera": (-70, -60),
        "Open start": (None, 150),
        "Undated": (None, None),
        "Belitung": (826, 850),
    }
    assert "Filtered 2 records by the scope rule" in log
    assert "Held 1 records the label decides" in log


def test_a_late_place_is_counted_by_the_scope_rule(load):
    rows, log = load(
        "pleiades",
        "id,title,reprLat,reprLong,country,minDate,maxDate\n"
        "1,Chan Chan,-8.1,-79.07,Peru,850,1470\n"
        "2,Edge,-8.2,-79.0,Peru,850,1500\n"
        "3,Colonial,-8.3,-79.0,Peru,850,1600\n",
    )
    assert {name: row["period_end"] for name, row in rows.items()} == {
        "Chan Chan": 1470,
        "Edge": 1500,
    }
    assert "Filtered 1 records by the scope rule" in log


def test_a_late_eruption_is_counted_by_the_scope_rule(load):
    eruptions = [
        {"id": "1", "volcano_name": "Ilopango", "lat": 13.67, "lon": -89.05, "year": 431},
        {"id": "2", "volcano_name": "Laki", "lat": 64.07, "lon": -18.24, "year": 1783},
    ]
    rows, log = load("volcanic_holvol", json.dumps({"eruptions": eruptions}))
    assert {name: row["period_start"] for name, row in rows.items()} == {"Ilopango": 431}
    assert "Filtered 1 records by the scope rule" in log
