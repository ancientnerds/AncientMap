# SPDX-License-Identifier: AGPL-3.0-only
"""D18/D28 credit checks for fresh exports and cached Shorts inputs."""

import json
import runpy
from pathlib import Path

import pytest
from PIL import Image

from pipeline.video import shorts_images, shorts_render
from pipeline.video.shorts_export import assemble_site

from .test_shorts import _EXPORT_ROW


def _image(number, **overrides):
    return {
        "id": number,
        "filename": f"{number}.webp",
        "original_url": f"https://example.org/{number}.jpg",
        "commons_page_url": None,
        "title": None,
        "author": "Photographer",
        "author_url": None,
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "is_hero": number == 1,
        "width": 1600,
        "height": 900,
        **overrides,
    }


@pytest.mark.parametrize(
    ("image", "eligible"),
    [
        ({}, False),
        (_image(1, license="  "), False),
        (_image(1, author=None), False),
        (_image(1, author="\t "), False),
        (_image(1, author=" Unknown "), False),
        (_image(1, license_url=" "), False),
        (_image(1, license_url="{{{tos_url}}}"), False),
        (_image(1, license_url="https://[bad-url"), False),
        ({"license": "CC BY", "author": "Photographer"}, False),
        (_image(1), True),
        ({"license": "Attribution"}, False),
        ({"license": "Attribution", "author": "Photographer"}, True),
        ({"license": " Public domain "}, True),
        ({"license": "PD-old-100"}, True),
        ({"license": "CC0 1.0"}, True),
    ],
)
def test_required_credit_depends_on_license(image, eligible):
    from pipeline.video.shorts_credits import has_full_credit

    assert has_full_credit(image) is eligible


def test_export_skips_uncredited_hero_and_preserves_eligible_order():
    images = [
        _image(1, author=None),
        _image(4, license="CC0", author=None, license_url=None),
        _image(3, license_url=None),
        _image(2),
    ]
    exported = assemble_site(_EXPORT_ROW, images)
    assert [img["id"] for img in exported["images"]] == [4, 2]


def test_exports_and_batch_planning_only_use_curated_sites(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock

    from pipeline.video import __main__ as video
    from pipeline.video.shorts_export import _LOOKUP_SQL, _SITE_SQL

    session = Mock()
    session.execute.return_value.mappings.return_value.all.return_value = []
    monkeypatch.setattr(video, "get_session", lambda: nullcontext(session))
    assert video.batch_candidates(3, 10) == []
    for sql in (_LOOKUP_SQL, _SITE_SQL, session.execute.call_args.args[0]):
        assert "s.source_id = 'ancient_nerds'" in str(sql)


async def test_cached_site_filters_before_download_limit(monkeypatch, tmp_path):
    downloaded = []

    async def download(candidate, target):
        downloaded.append(candidate.url)
        Image.new("RGB", (4, 3)).save(target)
        return True

    monkeypatch.setattr(shorts_images, "download_candidate", download)
    site = {"images": [_image(1, author=None), _image(2), _image(3)]}
    landed = await shorts_images.download_site_images(site, tmp_path, limit=1)
    assert downloaded == [site["images"][1]["original_url"]]
    assert [img["id"] for img in landed] == [2]


async def test_filter_cannot_relabel_an_old_download_with_the_same_local_name(
    monkeypatch, tmp_path
):
    async def download(candidate, target):
        Image.new("RGB", (4, 3)).save(target)
        return True

    monkeypatch.setattr(shorts_images, "download_candidate", download)
    site = {"images": [_image(1, author=None), _image(2, filename="가.jpg")]}
    Image.new("RGB", (1, 1)).save(tmp_path / "00_image.jpg")
    (first,) = await shorts_images.download_site_images(site, tmp_path)
    assert first["width"] == 4
    site["images"][1]["original_url"] = "https://example.org/new.jpg"
    (other,) = await shorts_images.download_site_images(site, tmp_path)
    assert first["local_path"] != other["local_path"]


def test_cached_selection_cannot_override_a_new_export(tmp_path, monkeypatch):
    def unexpected_fonts():
        pytest.fail("Renderer initialized with a stale selection")

    monkeypatch.setattr(shorts_render, "ensure_fonts", unexpected_fonts)
    for current in [[], [_image(1, author="Another")], [_image(1, original_url="other")]]:
        with pytest.raises(ValueError, match="credit"):
            shorts_render.render_short({"images": current}, [_image(1)], tmp_path, voice_id="test")


def test_cached_selection_with_missing_credit_stops_before_render(monkeypatch, tmp_path):
    def unexpected_fonts():
        pytest.fail("Renderer initialized before checking image credits")

    monkeypatch.setattr(shorts_render, "ensure_fonts", unexpected_fonts)
    site = assemble_site(_EXPORT_ROW, [])
    site["images"] = [_image(2), _image(1, author=None)]
    stills = [
        {**img, "local_path": str(tmp_path / img["filename"]), "score": 1.0}
        for img in site["images"]
    ]
    with pytest.raises(ValueError, match="(?i)credit"):
        shorts_render.render_short(site, stills, tmp_path, voice_id="test")
    assert not list(tmp_path.iterdir())


def test_cached_images_filtered_before_decode_and_model_call(monkeypatch, tmp_path):
    from pipeline.video import __main__ as video

    (tmp_path / "images.json").write_text(json.dumps([_image(1, author=None)]))
    monkeypatch.setattr(video.shorts_select, "judge_all", lambda *a: pytest.fail("Model called"))
    with pytest.raises(RuntimeError, match="only 0 usable"):
        video._select(_EXPORT_ROW, tmp_path, use_vlm=True)
    assert not (tmp_path / "selection.json").exists()


def test_audit_checks_only_on_screen_stills_including_missing_or_ambiguous_sources():
    from pipeline.video.shorts_credits import uncredited_stills

    selection = [_image(1, local_path="a"), _image(2, author=None, local_path="b")]
    timeline = [{"kind": "clip", "source": "flyover"}, {"kind": "still", "source": "a"}]
    description = "- 1.webp — Photographer (CC BY-SA 4.0) https://example.org/1.jpg https://creativecommons.org/licenses/by-sa/4.0/"
    assert uncredited_stills(selection, timeline, selection, description) == 0
    assert (
        uncredited_stills(
            selection, timeline, selection, description.split(" https://creativecommons")[0]
        )
        == 1
    )
    assert uncredited_stills(selection, timeline, [], description) == 1
    timeline.extend({"kind": "still", "source": name} for name in ("b", "c"))
    assert uncredited_stills(selection, timeline, selection, description) == 2
    assert (
        uncredited_stills(selection + [_image(3, local_path="a")], timeline, selection, description)
        == 3
    )


def test_credit_exceptions_match_the_remediation_rules():
    from pipeline.video import shorts_credits as credits

    rules = runpy.run_path(
        str(Path(__file__).resolve().parents[3] / "scripts/remediation/licenses.py")
    )
    assert credits.FREE_LICENSES == rules["FREE_LICENSES"]
    assert credits.FREE_LICENSE_PREFIXES == rules["FREE_LICENSE_PREFIXES"]
    assert credits.AUTHOR_ONLY_LICENSES == rules["AUTHOR_ONLY_LICENSES"]


def test_old_passing_audit_requires_credits_without_rewriting_history(tmp_path):
    from pipeline.video.shorts_audit import read_audit

    path = tmp_path / "audit.json"
    original = json.dumps({"ok": True, "checks": [], "measurements": {"stills_used": 1}})
    path.write_text(original)
    assert not read_audit(path)["ok"]
    (tmp_path / "render").mkdir()
    timeline = tmp_path / "render/timeline.json"
    timeline.write_text(json.dumps([{"kind": "still", "source": "a"}]))
    selection = tmp_path / "selection.json"
    (tmp_path / "site.json").write_text(json.dumps({"images": [_image(1)]}))
    description = tmp_path / "description.txt"
    description.write_text(
        "- 1.webp — Photographer (CC BY-SA 4.0) https://example.org/1.jpg https://creativecommons.org/licenses/by-sa/4.0/",
        encoding="utf-8",
    )
    selection.write_text(json.dumps({"stills": [_image(1, local_path="a", author=None)]}))
    failed = read_audit(path)
    assert not failed["ok"]
    assert [c["name"] for c in failed["checks"] if not c["ok"]] == ["image_credits"]
    selection.write_text(json.dumps({"stills": [_image(1, local_path="a")]}))
    assert read_audit(path)["ok"]
    timeline.write_text("[]")
    assert not read_audit(path)["ok"]
    assert path.read_text() == original
