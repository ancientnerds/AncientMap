# SPDX-License-Identifier: AGPL-3.0-only
"""Scheduler corruption must not prevent the next daily run."""

import json

import pytest

from pipeline.lyra import orchestrator


@pytest.mark.parametrize("data", [None, 42, False, [], "library"])
def test_non_mapping_step_state_is_unreadable(tmp_path, monkeypatch, caplog, data):
    path = tmp_path / "state.json"
    monkeypatch.setattr(orchestrator, "STEP_STATE_FILE", path)
    path.write_text(json.dumps(data))
    assert orchestrator._load_step_state() == {}
    assert caplog.text


@pytest.mark.parametrize("invalid", [True, float("inf"), float("nan"), 10**400, "bad"])
def test_unusable_timestamps_never_suppress_a_step(tmp_path, monkeypatch, caplog, invalid):
    path = tmp_path / "state.json"
    monkeypatch.setattr(orchestrator, "STEP_STATE_FILE", path)
    path.write_text(json.dumps({"library": 10, "prospect": invalid}))
    state = orchestrator._load_step_state()
    assert state == {"library": 10.0}
    assert orchestrator._interval_due("prospect", state, 10.0)
    assert caplog.text
