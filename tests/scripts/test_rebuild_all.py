"""Rebuild must propagate failures before touching dependent stages."""

import sys
from unittest.mock import Mock

import pytest

from scripts import rebuild_all


@pytest.mark.parametrize("options", [[], ["--skip-ingest", "--skip-export"]])
def test_download_failure_stops_rebuild(monkeypatch, options):
    run = Mock(side_effect=[False, True, True])
    monkeypatch.setattr(rebuild_all, "run", run)
    monkeypatch.setattr(sys, "argv", ["rebuild_all.py", *options])
    assert rebuild_all.main() == 1
    run.assert_called_once()
    assert run.call_args.args[0][1] == "scripts/download_all.py"


def test_existing_inputs_can_still_be_selected_explicitly(monkeypatch):
    run = Mock(return_value=True)
    monkeypatch.setattr(rebuild_all, "run", run)
    monkeypatch.setattr(sys, "argv", ["rebuild_all.py", "--skip-download"])
    assert rebuild_all.main() == 0
    assert [call.args[0][2] for call in run.call_args_list] == [
        "pipeline.unified_loader",
        "pipeline.static_exporter",
    ]
