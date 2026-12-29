# SPDX-License-Identifier: AGPL-3.0-only
"""The two download scripts run the sources that exist and are switched on."""

import importlib
import signal
import sys
from unittest.mock import Mock

import pytest
from loguru import logger

from pipeline import unified_loader
from pipeline.config import settings
from pipeline.ingesters import ArachneIngester, DAREIngester

pytest.importorskip("rich", reason="Pipeline CLI dependency from requirements-pipeline.txt")


@pytest.fixture
def load(monkeypatch, tmp_path):
    """Import a script without its process-wide signal and logging setup."""
    monkeypatch.setenv("DISABLE_LOGGING", "1")
    monkeypatch.setattr(signal, "signal", Mock())
    monkeypatch.setattr(type(logger), "remove", Mock())
    monkeypatch.setattr(type(logger), "add", Mock())
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path / "data" / "raw")
    monkeypatch.chdir(tmp_path)

    def run(name, *options):
        script = importlib.import_module(f"scripts.{name}")
        monkeypatch.setattr(sys, "argv", [f"{name}.py", *options])
        return script

    return run


@pytest.fixture
def fetched(monkeypatch, tmp_path):
    """Record which source is contacted, without a request."""
    calls = []
    for source in (ArachneIngester, DAREIngester):
        raw = tmp_path / f"{source.source_id}.json"
        raw.write_text('{"places": []}', encoding="utf-8")

        def fetch(self, raw=raw):
            calls.append(self.source_id)
            return raw

        monkeypatch.setattr(source, "fetch", fetch)
        monkeypatch.setattr(source, "parse", lambda self, path: iter([]))
    return calls


def _download_all(load, monkeypatch, *options):
    script = load("download_all", *options)
    two = {source: script.SOURCES[source] for source in ("arachne", "dare")}
    monkeypatch.setattr(script, "SOURCES", two)
    return script.main()


def test_download_leaves_out_a_switched_off_source(load, monkeypatch, fetched, capsys):
    assert _download_all(load, monkeypatch, "--force") == 0
    assert fetched == ["dare"]
    assert "DISABLED" in capsys.readouterr().out


def test_download_refuses_a_switched_off_source_by_name(load, monkeypatch, fetched, capsys):
    assert _download_all(load, monkeypatch, "--source", "arachne", "--force") == 1
    assert not fetched
    assert "CC BY-NC-ND" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("source", "contacted", "failed"), [("all", ["dare"], False), ("arachne", [], True)]
)
def test_ingester_check_respects_a_switched_off_source(
    load, monkeypatch, fetched, capsys, source, contacted, failed
):
    script = load("test_ingesters", source)
    two = {name: script.INGESTERS[name] for name in ("arachne",)}
    monkeypatch.setattr(script, "INGESTERS", {**two, "dare": (DAREIngester, "DARE")})
    if failed:
        with pytest.raises(SystemExit, match="1"):
            script.main()
        assert "Error: Arachne uses CC BY-NC-ND" in capsys.readouterr().out
    else:
        script.main()
    assert fetched == contacted


def test_a_full_load_asks_for_no_file_the_downloader_leaves_out(load, monkeypatch):
    script = load("download_all")
    for source, ingester in script.INGESTERS.items():
        if ingester.available:
            folder = settings.pipeline.data_raw_dir / source
            folder.mkdir(parents=True)
            pattern = unified_loader.SOURCE_CONFIG[source].get("file_pattern", "*.json")
            (folder / pattern.replace("*", "data")).write_text("downloaded", encoding="utf-8")

    class ReachedDatabase(Exception):
        pass

    monkeypatch.setattr(unified_loader, "get_session", Mock(side_effect=ReachedDatabase))
    with pytest.raises(ReachedDatabase):
        unified_loader.UnifiedLoader(skip_backup=True).load_all()
