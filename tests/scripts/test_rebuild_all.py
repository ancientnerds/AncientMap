"""A rebuild ends with an error when one of its steps failed, and says how many went well."""

import sys

from scripts import rebuild_all

DOWNLOAD, INGEST, EXPORT = (
    "scripts/download_all.py",
    "pipeline.unified_loader",
    "pipeline.static_exporter",
)


def _rebuild(monkeypatch, *options, failing=()):
    """Run the rebuild. Returns its exit code and the steps it started."""
    started = []

    def run(cmd, _description):
        step = next(part for part in cmd if part in (DOWNLOAD, INGEST, EXPORT))
        started.append(step)
        return step not in failing

    monkeypatch.setattr(rebuild_all, "run", run)
    monkeypatch.setattr(sys, "argv", ["rebuild_all.py", *options])
    return rebuild_all.main(), started


def test_one_unavailable_server_does_not_block_the_other_sources(monkeypatch, capsys):
    code, started = _rebuild(monkeypatch, failing=[DOWNLOAD])
    assert started == [DOWNLOAD, INGEST, EXPORT]
    assert code == 1
    assert "2/3 steps OK" in capsys.readouterr().out


def test_a_failed_download_alone_is_an_error(monkeypatch):
    code, started = _rebuild(monkeypatch, "--skip-ingest", "--skip-export", failing=[DOWNLOAD])
    assert (code, started) == (1, [DOWNLOAD])


def test_a_failed_ingestion_stops_before_the_export(monkeypatch):
    assert _rebuild(monkeypatch, failing=[INGEST]) == (1, [DOWNLOAD, INGEST])


def test_a_rebuild_without_a_failure_succeeds(monkeypatch):
    assert _rebuild(monkeypatch) == (0, [DOWNLOAD, INGEST, EXPORT])


def test_existing_inputs_can_still_be_selected_explicitly(monkeypatch):
    assert _rebuild(monkeypatch, "--skip-download") == (0, [INGEST, EXPORT])
