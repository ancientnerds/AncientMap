"""Legacy paper maintenance must keep source links and unmovable images intact."""

import json
from types import SimpleNamespace

import pytest

from pipeline.lyra import hero_picker, reflow_images, rewrite_image_captions
from tests.fake_sql import RecordingSession

PARAGRAPH = "Several stones mark the old entrance to the temple."
PATH = "/data/research-images/temple/"
SOURCE = "https://example.org/Rock_(1904).jpg?ref=%28A%29#(B)"
ENCODED = "https://example.org/Rock_%281904%29.jpg?ref=%28A%29#%28B%29"


def _entry(name, **changes):
    return {
        "title": name,
        "web_path": f"{PATH}{name}.jpg",
        "source_url": f"https://example.org/{name}",
        "source_name": "wikimedia",
        "section_heading": "Temple",
        "paragraph_text": PARAGRAPH,
        **changes,
    }


def _block(name, source=None):
    url = source or f"https://example.org/{name}"
    return f"![gallery:old|{name}]({PATH}{name}.jpg)\n\n*Old {name}.*\n[Source]({url})"


@pytest.mark.parametrize("old_url", [SOURCE, ENCODED])
@pytest.mark.parametrize("field", ["source_url", "license_url"])
def test_caption_rewrite_keeps_one_complete_encoded_source(old_url, field):
    entry = _entry("rock", source_url="")
    entry[field] = SOURCE
    report = f"{_block('rock', old_url)}\n\nText after the image."
    updated, count = rewrite_image_captions._rewrite_report(report, [entry])
    assert count == 1
    assert updated.startswith(f"![gallery:old|rock]({PATH}rock.jpg)")
    assert updated.endswith(f"[Source]({ENCODED})\n\nText after the image.")
    assert rewrite_image_captions._rewrite_report(updated, [entry]) == (updated, 1)


def _apply(monkeypatch, names, entries):
    report = f"## Temple\n\n{PARAGRAPH}\n\nNext paragraph.\n\n"
    report += "\n\n".join(_block(name) for name in names)
    payload = {"report": report, "probative_images": entries}
    paper = {"id": "test", "slug": "one", "result_json": json.dumps(payload)}
    session = RecordingSession({"UPDATE research_requests": [object()]})
    monkeypatch.setattr(reflow_images, "engine", SimpleNamespace(connect=lambda: session))
    _, stats, _ = reflow_images._process(paper, apply=True)
    assert session.commits == 1
    return json.loads(session.log[0][1]["json"]), stats


@pytest.mark.parametrize(
    "changes, missing",
    [
        ({"section_heading": "[inline]"}, 0),
        ({"paragraph_text": ""}, 1),
        ({"section_heading": "Lost heading"}, 1),
    ],
)
def test_mixed_reflow_keeps_the_unmovable_block_and_metadata(monkeypatch, changes, missing):
    fixed = _entry("fixed", **changes)
    saved, stats = _apply(monkeypatch, ["move", "fixed", "unknown"], [_entry("move"), fixed])
    assert stats["reflowed"] == 1 and stats["anchor_missing"] == missing
    report = saved["report"]
    assert report.index("move.jpg") < report.index("Next paragraph.")
    assert report.endswith(_block("fixed") + "\n\n" + _block("unknown"))
    assert fixed in saved["probative_images"]


def test_reflow_still_collapses_an_intentional_source_duplicate(monkeypatch):
    first = _entry("first")
    duplicate = _entry("second", source_url=first["source_url"])
    saved, stats = _apply(monkeypatch, ["first", "second"], [first, duplicate])
    assert stats["duplicates_collapsed"] == 1
    assert saved["report"].count("first.jpg") == 1
    assert "second.jpg" not in saved["report"]
    assert saved["probative_images"] == [first]


def test_an_unplaceable_entry_cannot_supersede_the_only_visible_copy(monkeypatch):
    unavailable = _entry("missing", paragraph_text="")
    original = _entry("visible", source_url=unavailable["source_url"])
    saved, _ = _apply(monkeypatch, ["move", "visible"], [_entry("move"), unavailable, original])
    assert "visible.jpg" in saved["report"]
    assert original in saved["probative_images"]


def test_banner_and_reflow_both_use_the_stored_description_and_credit():
    entry = _entry("Rock", artist="A. Smith", description="Carved limestone", rationale="Temple")
    hero = hero_picker.hero_from_entry(entry)
    report, _ = reflow_images._reflow_report(f"## Temple\n\n{PARAGRAPH}", [entry])
    assert hero["caption"] == "Rock. Photo: A. Smith / Wikimedia Commons. Carved limestone"
    assert f"*{hero['caption']}.*\n[Source]({hero['sourceUrl']})" in report


def test_reflow_consumes_the_whole_legacy_link_and_stays_idempotent():
    entry = _entry("rock_(1904)", source_url=SOURCE)
    original = f"## Temple\n\n{PARAGRAPH}\n\n{_block('rock_(1904)', SOURCE)}\n\nAfter."
    updated, stats = reflow_images._reflow_report(original, [entry])
    assert stats["stripped"] == 1
    assert updated.count("rock_%281904%29.jpg") == 1
    assert updated.endswith(f"[Source]({ENCODED})\n\nAfter.")
    assert reflow_images._reflow_report(updated, [entry])[0] == updated


def test_reflow_with_no_usable_anchors_does_not_write(monkeypatch):
    payload = {"report": _block("rock"), "probative_images": [_entry("rock", paragraph_text="")]}
    paper = {"id": "test", "slug": "one", "result_json": json.dumps(payload)}
    monkeypatch.setattr(reflow_images, "engine", None)
    _, stats, reason = reflow_images._process(paper, apply=True)
    assert stats["anchor_missing"] == 1 and stats["stripped"] == 0
    assert reason.startswith("no change")
