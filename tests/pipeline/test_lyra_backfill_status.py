"""Batch callers need to distinguish a missing paper from an empty queue."""

import json
import runpy
import sys
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from pipeline import database
from pipeline.lyra import backfill_probative_images as backfill
from pipeline.lyra import theo_publishing


@pytest.mark.parametrize(
    ("args", "status", "queries"),
    [
        (["--slug", "does-not-exist", "--apply"], 1, 1),
        (["--all"], 0, 1),
        (["--apply"], 2, 0),
        (["--slug", "one", "--all", "--apply"], 2, 0),
        (["--slug", "", "--all", "--apply"], 2, 0),
        (["--slug", "", "--apply"], 2, 0),
    ],
)
def test_backfill_cli_status_for_empty_selection(monkeypatch, args, status, queries):
    module = "pipeline.lyra.backfill_probative_images"
    engine = MagicMock()
    query = engine.connect.return_value.__enter__.return_value.execute
    query.return_value.fetchall.return_value = []
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(theo_publishing, "refuse_journalled_paper", Mock())
    monkeypatch.delitem(sys.modules, module, raising=False)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(sys, "argv", [module, *args])

    with pytest.raises(SystemExit) as exc:
        runpy.run_module(module, run_name="__main__")

    assert exc.value.code == status
    assert query.call_count == queries


_REPORT = "# Paper\n\nDetails of the dig."
_NEW = "/data/research-images/paper/new.jpg"
_COVER = "/data/research-images/paper/cover.jpg"
_WITH_IMAGE = f"{_REPORT}\n\n![Dig]({_NEW})"


@pytest.fixture
def paper(monkeypatch):
    row = {"slug": "one", "id": "paper", "question": "Where?"}
    monkeypatch.setattr(backfill, "_fetch_papers", lambda slug: [row])
    monkeypatch.setattr(backfill, "engine", MagicMock())
    monkeypatch.setattr(backfill, "write_unjournalled_result", Mock())
    monkeypatch.setattr(backfill, "_delete_unreferenced_images", Mock())
    monkeypatch.setattr(backfill, "pick_hero_image", Mock(return_value={"src": _NEW}))
    monkeypatch.setattr(
        backfill,
        "embed_probative_images",
        AsyncMock(return_value=(_WITH_IMAGE, [{"web_path": _NEW}], {}, {}, {})),
    )
    return row


@pytest.mark.parametrize("payload", ["{", "[]", "{}", '{"report":" "}', '{"report":1}'])
async def test_invalid_stored_report_fails_before_embedding(paper, payload):
    paper["result_json"] = payload
    assert await backfill.backfill("one", apply=True, process_all=False) == 1
    backfill.embed_probative_images.assert_not_awaited()
    backfill.write_unjournalled_result.assert_not_called()


async def test_no_candidates_does_not_count_as_success(paper):
    paper["result_json"] = json.dumps({"report": _REPORT})
    backfill.embed_probative_images.return_value = (_REPORT, [], {}, {}, {})
    assert await backfill.backfill("one", apply=True, process_all=False) == 1
    backfill.write_unjournalled_result.assert_not_called()


async def test_initial_fill_updates_matching_public_snapshot(paper):
    paper["result_json"] = json.dumps({"report": _REPORT, "published_report": _REPORT})
    assert await backfill.backfill("one", apply=True, process_all=False) == 0
    saved = backfill.write_unjournalled_result.call_args.args[2]
    assert saved["report"] == saved["published_report"] == _WITH_IMAGE
    backfill._delete_unreferenced_images.assert_not_called()


@pytest.mark.parametrize("replace", [False, True])
async def test_curated_snapshot_cannot_be_reported_as_refreshed(paper, replace):
    paper["result_json"] = json.dumps(
        {
            "report": _REPORT,
            "published_report": "# Paper\n\nCurated text.",
            "published_hero_image": {"src": _COVER},
        }
    )
    assert await backfill.backfill("one", True, False, replace=replace) == 1
    backfill.embed_probative_images.assert_not_awaited()
    backfill.write_unjournalled_result.assert_not_called()
    backfill._delete_unreferenced_images.assert_not_called()


async def test_replacement_preserves_cover_still_referenced_in_markdown(paper):
    cover = f"![Cover]({_COVER})\n\n"
    paper["result_json"] = json.dumps({"report": cover + _REPORT})
    backfill.embed_probative_images.return_value = (
        cover + _WITH_IMAGE,
        [{"web_path": _NEW}],
        {},
        {},
        {},
    )
    assert await backfill.backfill("one", True, False, replace=True) == 0
    keep = backfill._delete_unreferenced_images.call_args.args[1]
    assert _COVER in keep and _NEW in keep


@pytest.mark.parametrize("report", [_REPORT, _WITH_IMAGE])
async def test_dry_run_and_existing_images_are_successful_noops(paper, report):
    paper["result_json"] = json.dumps({"report": report})
    assert await backfill.backfill("one", False, False) == 0
    backfill.embed_probative_images.assert_not_awaited()
    backfill.write_unjournalled_result.assert_not_called()
