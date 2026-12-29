"""Reusing a successful audit requires the export and output it measured."""

import json
import os

import pytest

from pipeline.video import shorts_audit as audit
from pipeline.video import shorts_ledger


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "change", ["card", "pin", "missing_video", "new_video", "status", "failed_check"]
)
def test_stale_success_does_not_skip_the_next_batch(tmp_path, change):
    site = {"slug": "one", "card_text": "A wall.", "card_text_sha256": audit.card_sha256("A wall.")}
    video = tmp_path / "one.mp4"
    video.write_bytes(b"audited")
    (tmp_path / "render").mkdir()
    _write(tmp_path / "render/timeline.json", [])
    _write(tmp_path / "selection.json", {"stills": []})
    _write(tmp_path / "site.json", site)
    path = tmp_path / "audit.json"
    report = {
        "ok": True,
        "checks": [{"name": "duration", "ok": True, "value": "ok"}],
        "measurements": {
            "slug": site["slug"],
            "video": str(video),
            "stills_used": 0,
            **audit.card_trace(site),
        },
    }
    _write(path, report)
    assert audit.read_audit(path)["ok"] is True
    if change == "card":
        _write(tmp_path / "site.json", {**site, "card_text": "A gate."})
    elif change == "pin":
        _write(tmp_path / "site.json", {**site, "card_text_sha256": None})
    elif change == "missing_video":
        video.unlink()
    elif change == "new_video":
        video.write_bytes(b"not yet audited")
        later = path.stat().st_mtime + 10
        os.utime(video, (later, later))
    elif change == "status":
        _write(path, {**report, "ok": "false"})
    else:
        report["checks"][0]["ok"] = False
        _write(path, report)
    old = path.read_bytes()
    assert audit.read_audit(path)["ok"] is False
    assert path.read_bytes() == old


def test_ledger_cannot_assign_the_last_of_two_ids_to_a_still(tmp_path):
    (tmp_path / "render").mkdir()
    _write(tmp_path / "render/timeline.json", [{"kind": "still", "source": "a.jpg"}])
    stills = [{"id": i, "local_path": "a.jpg"} for i in [1, 2]]
    _write(tmp_path / "selection.json", {"stills": stills})
    with pytest.raises(LookupError, match="a.jpg"):
        shorts_ledger.used_image_ids(tmp_path)
