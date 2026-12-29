"""A rollback writes immediately. A dry run may never dispatch it."""

import sys
from unittest.mock import Mock

import pytest

from pipeline.lyra import story_reverify, story_site_link


@pytest.mark.parametrize("module", [story_reverify, story_site_link])
def test_dry_run_cannot_trigger_rollback(monkeypatch, module):
    rollback = Mock(return_value={})
    monkeypatch.setattr(module, "rollback", rollback)
    monkeypatch.setattr(sys, "argv", [module.__name__, "--rollback", "123", "--dry-run"])
    with pytest.raises(SystemExit) as exc:
        module.main()
    assert exc.value.code == 2
    rollback.assert_not_called()


def test_conflicting_story_actions_do_not_pick_the_first_writer(monkeypatch):
    rollback = Mock(return_value={})
    reinstate = Mock(return_value={})
    monkeypatch.setattr(story_reverify, "rollback", rollback)
    monkeypatch.setattr(story_reverify, "reinstate", reinstate)
    monkeypatch.setattr(sys, "argv", ["story_reverify", "--rollback", "123", "--reinstate", "124"])
    with pytest.raises(SystemExit) as exc:
        story_reverify.main()
    assert exc.value.code == 2
    rollback.assert_not_called()
    reinstate.assert_not_called()
