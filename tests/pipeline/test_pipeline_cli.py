# SPDX-License-Identifier: AGPL-3.0-only
"""The pipeline CLI must respect a disabled source and name the state of a run once."""

from contextlib import nullcontext
from unittest.mock import Mock

import pytest

pytest.importorskip("rich", reason="Pipeline CLI dependency from requirements-pipeline.txt")

from click.testing import CliRunner

from pipeline import main
from pipeline.config import settings
from pipeline.ingesters import ArachneIngester, ParsedSite


@pytest.fixture
def ingester(monkeypatch):
    ingester = Mock(available=True, unavailable_reason=None)
    monkeypatch.setitem(main.INGESTERS, "pleiades", lambda: nullcontext(ingester))
    return ingester


def test_preview_does_not_contact_a_disabled_source(ingester):
    ingester.available = False
    ingester.unavailable_reason = "The licence forbids it"
    ingester.parse.return_value = iter([])
    result = CliRunner().invoke(main.cli, ["preview", "pleiades"])
    ingester.fetch.assert_not_called()
    assert result.exit_code == 1
    assert "The licence forbids it" in result.output


def test_preview_shows_an_available_source(ingester):
    ingester.parse.return_value = iter([ParsedSite(source_id="1", name="Troy", lat=39, lon=26)])
    result = CliRunner().invoke(main.cli, ["preview", "pleiades"])
    assert result.exit_code == 0
    assert "Troy" in result.output


def test_preview_reports_an_unknown_source_to_its_caller():
    result = CliRunner().invoke(main.cli, ["preview", "atlantis"])
    assert "Unknown source: atlantis" in result.output
    assert result.exit_code == 1


@pytest.mark.parametrize(("saved", "label"), [(3, "OK"), (0, "EMPTY")])
def test_a_run_with_saved_records_is_not_reported_as_empty(ingester, saved, label):
    ingester.run.return_value = main.IngesterResult(
        source_id="pleiades", success=True, records_saved=saved, errors=["4: Missing name"]
    )
    result = CliRunner().invoke(main.cli, ["ingest", "pleiades", "--skip-fetch"])
    details = result.output.split("need attention:")[1]
    assert f"{label} pleiades" in details
    assert "4: Missing name" in details


@pytest.fixture
def two_sources(monkeypatch, tmp_path, ingester):
    """Pleiades works, Arachne is switched off."""
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)
    ingester.run.return_value = main.IngesterResult(
        source_id="pleiades", success=True, records_saved=1
    )
    ingester.verify.return_value = main.VerifyResult(source_id="pleiades", success=True)
    pleiades = Mock(available=True, side_effect=lambda: nullcontext(ingester))
    monkeypatch.setattr(main, "INGESTERS", {"arachne": ArachneIngester, "pleiades": pleiades})
    return ingester


@pytest.mark.parametrize(
    "command",
    [
        ["ingest", "all"],
        ["ingest", "all", "--verify-first"],
        ["ingest", "all", "--skip-fetch"],
        ["verify", "all"],
    ],
    ids=" ".join,
)
def test_all_sources_are_the_ones_that_are_switched_on(two_sources, command):
    result = CliRunner().invoke(main.cli, command)
    assert result.exit_code == 0, result.output
    assert (two_sources.verify if "verify" in command else two_sources.run).called
    # The one left out is named with its reason, not counted as a failure.
    assert "Switched off: arachne" in result.output
    assert "CC BY-NC-ND" in result.output


@pytest.mark.parametrize("command", ["ingest", "verify"])
def test_naming_a_switched_off_source_still_fails(two_sources, command):
    result = CliRunner().invoke(main.cli, [command, "arachne"])
    assert result.exit_code == 1
    assert "CC BY-NC-ND" in result.output
