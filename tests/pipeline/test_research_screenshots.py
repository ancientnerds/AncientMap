"""Frames shared by several stories are published only after successful extraction."""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from pipeline.lyra import screenshot_extractor as shots

VIDEO_ID = "abcdefghijk"


def _items(monkeypatch, tmp_path, count=1):
    session = MagicMock()
    query = session.return_value.__enter__.return_value.query.return_value
    rows = [
        SimpleNamespace(
            id=i, video_id=VIDEO_ID, timestamp_seconds=0, screenshot_attempts=0, screenshot_url=None
        )
        for i in range(count)
    ]
    query.join.return_value.filter.return_value.limit.return_value.all.return_value = rows
    monkeypatch.setattr(shots, "get_session", session)
    monkeypatch.setattr(shots, "SCREENSHOTS_DIR", tmp_path)
    monkeypatch.setattr(shots, "get_proxy_url", lambda settings: None)
    return rows


def test_a_shared_timestamp_downloads_once_and_assigns_each_row(monkeypatch, tmp_path):
    rows = _items(monkeypatch, tmp_path, 2)

    def write(video_id, stamp, path, proxy):
        path.write_bytes(b"frame")
        return "ok"

    extract = Mock(side_effect=write)
    monkeypatch.setattr(shots, "_extract_frame", extract)
    assert shots.extract_screenshots(None) == len(rows)
    extract.assert_called_once()
    assert rows[0].screenshot_url == rows[1].screenshot_url
    assert (tmp_path / f"{VIDEO_ID}_{shots.SCREENSHOT_OFFSET}.webp").read_bytes() == b"frame"


def test_failed_encoder_output_is_never_reused_next_cycle(monkeypatch, tmp_path):
    (row,) = _items(monkeypatch, tmp_path)

    def fail(video_id, stamp, path, proxy):
        path.write_bytes(b"truncated")
        return "failed"

    monkeypatch.setattr(shots, "_extract_frame", fail)
    assert shots.extract_screenshots(None) == 0
    assert shots.extract_screenshots(None) == 0
    assert row.screenshot_url is None


def test_backfill_cannot_reinterpret_the_suffix_as_some_other_video():
    assert shots.parse_screenshot_filename(f"extra{VIDEO_ID}_45.webp") is None


@pytest.mark.parametrize(
    ("status", "width", "outcome"),
    [
        ("ok", 1280, "upgraded"),
        ("ok", 640, "not_wider"),
        ("gone", 0, "gone"),
        ("failed", 0, "failed"),
    ],
)
def test_backfill_preserves_the_old_frame_unless_the_new_one_is_wider(
    monkeypatch, tmp_path, status, width, outcome
):
    session = MagicMock()
    query = session.return_value.__enter__.return_value.query.return_value
    old = tmp_path / f"{VIDEO_ID}_45.webp"
    old.write_bytes(b"old")
    query.filter.return_value.order_by.return_value.all.return_value = [(1, old.name)]
    monkeypatch.setattr(shots, "get_session", session)
    monkeypatch.setattr(shots, "SCREENSHOTS_DIR", tmp_path)
    monkeypatch.setattr(shots, "get_proxy_url", lambda settings: None)
    monkeypatch.setattr(shots, "_image_width", lambda path: 854 if path == old else width)

    def write(video_id, stamp, path, proxy):
        path.write_bytes(b"new")
        return status

    monkeypatch.setattr(shots, "_extract_frame", write)
    stats = shots.backfill_hires(None, sleep_seconds=0)
    assert stats[outcome] == 1
    assert old.read_bytes() == (b"new" if outcome == "upgraded" else b"old")
    assert list(tmp_path.iterdir()) == [old]
