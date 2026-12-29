"""The historical MiniMax probes contain time left in the week."""

import sys
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from scripts import theo_plan_cost


def test_weekly_time_is_never_reported_as_tokens_or_a_cost_ratio(monkeypatch, capsys):
    session = Mock()
    session.execute.return_value.fetchall.return_value = [
        SimpleNamespace(day="2026-12-01", hours=1, total_tokens=200, s=7200000, e=3600000, q="one"),
        SimpleNamespace(day="2026-12-02", hours=None, total_tokens=None, s=0, e=42, q="two"),
    ]
    monkeypatch.setattr(theo_plan_cost, "get_session", lambda: nullcontext(session))
    monkeypatch.setattr(sys, "argv", ["theo_plan_cost.py", "--limit", "2"])
    theo_plan_cost.main()
    report = capsys.readouterr().out
    assert "weekly time left" in report
    assert "start (ms)" in report and "end (ms)" in report
    assert "reported tokens" in report
    assert "gap" not in report and "reset" not in report
    assert "200 7200000 3600000 one" in " ".join(report.split())
    assert "— — 0 42 two" in " ".join(report.split())
    assert session.execute.call_args.args[1] == {"lim": 2}
