# SPDX-License-Identifier: AGPL-3.0-only
"""Wave 1 hands files from step to step: a failed step leaves the files of an earlier run behind."""

import subprocess
from unittest.mock import Mock

import pytest

from scripts import audit_enrich

STEPS = ["export_card_sites", "enrich_reconcile", "enrich_fetch_claims", "enrich_wiki_select"]


@pytest.fixture
def steps(monkeypatch, tmp_path):
    """Start no script. `failing` is the one that exits with an error."""
    started = []

    def run(cmd, **_):
        script = cmd[1].removeprefix("scripts/").removesuffix(".py")
        started.append(script)
        code = int(script == run.failing)
        return subprocess.CompletedProcess(cmd, code, stdout="done", stderr="HTTP 429")

    run.failing = None
    monkeypatch.setattr(audit_enrich.subprocess, "run", Mock(side_effect=run))
    monkeypatch.setattr(audit_enrich, "OUTPUT_DIR", tmp_path)
    return run, started


@pytest.mark.parametrize("failing", STEPS)
def test_a_failed_step_stops_the_wave_before_the_import(steps, failing):
    run, started = steps
    run.failing = failing
    with pytest.raises(RuntimeError, match="HTTP 429"):
        audit_enrich.run_enrichment_pipeline()
    assert started == STEPS[: STEPS.index(failing) + 1]


def test_a_complete_wave_ends_with_the_import(steps):
    _, started = steps
    stats = audit_enrich.run_enrichment_pipeline()
    assert started == [*STEPS, "enrich_import"]
    assert set(stats.values()) == {"OK"}
