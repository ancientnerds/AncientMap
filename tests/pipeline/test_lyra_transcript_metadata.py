"""Only a valid YouTube response can permanently disqualify an omitted video."""

from unittest.mock import Mock

import pytest

from pipeline.lyra import transcript_fetcher as transcripts
from pipeline.utils import http


@pytest.mark.parametrize(
    "answer",
    [
        {},
        [],
        {"items": None},
        {"items": [{}]},
        {"items": ["bad"]},
        {"error": {"code": 403}, "items": []},
        {"items": [{"id": "another"}]},
    ],
)
def test_invalid_video_answer_never_means_every_video_was_private(monkeypatch, answer):
    response = Mock()
    response.json.return_value = answer
    monkeypatch.setattr(http, "fetch_with_retry", Mock(return_value=response))
    assert transcripts._fetch_videos_metadata_batch(["one"], "test") is None


def test_empty_result_still_means_private_or_deleted(monkeypatch):
    response = Mock()
    response.json.return_value = {"items": []}
    monkeypatch.setattr(http, "fetch_with_retry", Mock(return_value=response))
    assert transcripts._fetch_videos_metadata_batch(["one"], "test") == {}


def test_missing_time_zone_never_crashes_the_playlist(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "items": [
            {
                "snippet": {
                    "publishedAt": "2026-01-02T03:04:05",
                    "title": "Fieldwork",
                    "resourceId": {"videoId": "one"},
                }
            }
        ]
    }
    monkeypatch.setattr(http, "fetch_with_retry", Mock(return_value=response))
    assert transcripts.get_recent_videos(Mock(id="UC1"), 1, "test") == []


@pytest.mark.parametrize("batch", [False, True])
def test_youtube_metadata_failure_does_not_log_request_parameters(monkeypatch, caplog, batch):
    fake = "example-test-value"
    monkeypatch.setattr(
        http, "fetch_with_retry", Mock(side_effect=RuntimeError(f"request?key={fake}"))
    )
    if batch:
        assert transcripts._fetch_videos_metadata_batch(["one"], fake) is None
    else:
        assert transcripts._fetch_metadata_youtube_api("one", fake) is None
    assert caplog.text
    assert fake not in caplog.text
