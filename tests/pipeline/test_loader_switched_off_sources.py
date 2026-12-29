# SPDX-License-Identifier: AGPL-3.0-only
"""A full load does not wait for a file that no command downloads."""

import pytest
from loguru import logger

from pipeline import unified_loader as loader
from pipeline.config import settings
from pipeline.ingesters import ArachneIngester, PleiadesIngester
from tests.fake_sql import RecordingSession


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Pleiades has its raw file, the switched-off Arachne has none."""
    assert PleiadesIngester.available and not ArachneIngester.available
    session = RecordingSession(
        {"INSERT INTO unified_sites": [("site",)], "UPDATE source_meta": [("source",)]}
    )
    monkeypatch.setattr(loader, "get_session", lambda: session)
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)
    sources = {key: loader.SOURCE_CONFIG[key] for key in ("ancient_nerds", "arachne", "pleiades")}
    monkeypatch.setattr(loader, "SOURCE_CONFIG", sources)
    (tmp_path / "pleiades").mkdir()
    (tmp_path / "pleiades" / "pleiades-places.csv").write_text(
        "id,title,reprLat,reprLong,country\n1,Rome,41,12,Italy\n", encoding="utf-8"
    )
    run = loader.UnifiedLoader(skip_backup=True)
    run.session = session
    return run


def _deleted(run):
    return [params["sid"] for sql, params in run.session.log if "DELETE FROM" in sql]


@pytest.mark.parametrize("skip_loaded", [False, True])
def test_a_full_load_leaves_out_a_switched_off_source_without_a_file(run, skip_loaded):
    messages = []
    sink = logger.add(messages.append, format="{message}")
    try:
        run.load_all(skip_loaded=skip_loaded)
    finally:
        logger.remove(sink)
    assert _deleted(run) == list(run.stats) == ["pleiades"]
    (left_out,) = [m for m in messages if "arachne" in m]
    assert ArachneIngester.unavailable_reason in left_out


def test_a_file_that_is_still_there_is_loaded_as_before(run, monkeypatch):
    (run.raw_dir / "arachne").mkdir()
    (run.raw_dir / "arachne" / "arachne.json").write_text("raw", encoding="utf-8")
    monkeypatch.setattr(
        run, "_parse_arachne", lambda *_: iter([{"source_record_id": "1", "name": "A", "lat": 41}])
    )
    run.load_all()
    assert _deleted(run) == list(run.stats) == ["arachne", "pleiades"]


def test_a_missing_file_of_a_switched_on_source_still_stops_the_full_load(run):
    (run.raw_dir / "pleiades" / "pleiades-places.csv").unlink()
    with pytest.raises(FileNotFoundError, match="pleiades"):
        run.load_all()
    assert not run.session.log


def test_a_switched_off_source_asked_for_by_name_still_needs_its_file(run):
    with pytest.raises(FileNotFoundError, match="arachne"):
        run.load_all("arachne")
    assert not run.session.log
