"""The Token Plan reports milliseconds to reset separately from quota percentages."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pipeline.lyra import config, minimax_shared


def _read(monkeypatch, payload):
    client = MagicMock()
    response = client.__enter__.return_value.get.return_value
    response.status_code = 200
    response.json.return_value = payload
    settings = SimpleNamespace(minimax_api_key="test", minimax_base_url="https://example.org")
    monkeypatch.setattr(config, "_get_settings", lambda: settings)
    monkeypatch.setattr(minimax_shared, "create_minimax_client", lambda *args: client)
    monkeypatch.setattr(minimax_shared, "_quota_cache", {})
    return minimax_shared.probe_minimax_quota(force=True)


def test_remaining_time_is_not_a_token_balance(monkeypatch):
    now_ms = 1_790_786_330_967
    week_ms = 200_000_000
    interval_ms = 2_000_000
    general = {
        "model_name": "general",
        "current_interval_remaining_percent": 71,
        "current_weekly_remaining_percent": 34,
        "end_time": now_ms + interval_ms,
        "remains_time": interval_ms,
        "weekly_end_time": now_ms + week_ms,
        "weekly_remains_time": week_ms,
    }
    reading = _read(monkeypatch, {"model_remains": [{"model_name": "video"}, general]})

    assert reading["ok"] is True
    assert reading["five_hour_remaining_percent"] == 71
    assert reading["weekly_remaining_percent"] == 34
    assert "weekly_remains_tokens" not in reading
    assert "five_hour_remains_tokens" not in reading
    assert reading["weekly_end_time"] - reading["weekly_remains_ms"] == now_ms
    assert reading["five_hour_end_time"] - reading["five_hour_remains_ms"] == now_ms


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"model_remains": []},
        {"model_remains": [{"model_name": "video", "current_interval_remaining_percent": 90}]},
        {"model_remains": [{"model_name": "general"}]},
        {
            "base_resp": {"status_code": 1004},
            "model_remains": [{"model_name": "general", "current_interval_remaining_percent": 90}],
        },
    ],
)
def test_http_200_without_a_quota_is_not_a_successful_probe(monkeypatch, payload):
    reading = _read(monkeypatch, payload)
    assert reading["ok"] is False
    assert reading["error"]
    assert reading.get("five_hour_remaining_percent") is None


@pytest.mark.parametrize(
    "field, bad",
    [
        ("current_interval_remaining_percent", True),
        ("current_interval_remaining_percent", "25"),
        ("current_weekly_remaining_percent", float("nan")),
        ("current_weekly_remaining_percent", float("inf")),
        ("current_weekly_remaining_percent", 101),
        ("current_interval_remaining_percent", -1),
        ("weekly_remains_time", float("nan")),
        ("remains_time", float("inf")),
    ],
)
def test_invalid_plan_reading_cannot_imply_available_quota(monkeypatch, field, bad):
    general = {
        "model_name": "general",
        "current_interval_remaining_percent": 80,
        "current_weekly_remaining_percent": 75,
        field: bad,
    }
    reading = _read(monkeypatch, {"model_remains": [general]})
    assert reading["ok"] is False
    assert reading["error"]


def test_weekly_zero_remains_a_measurement_without_the_short_window(monkeypatch):
    model = {"model_name": minimax_shared.MINIMAX_MODEL, "current_weekly_remaining_percent": 0}
    reading = _read(monkeypatch, {"model_remains": [model]})
    assert reading["ok"] is True
    assert reading["weekly_remaining_percent"] == 0
    assert reading["five_hour_remaining_percent"] is None
