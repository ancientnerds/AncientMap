"""A research backfill must publish the same bytes whose image verdict it records."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from pipeline.lyra.handlers import probative_images as images
from pipeline.lyra.image_fetcher import ImageCandidate


@pytest.mark.parametrize("strategy", ["exact", "failed", "section_fallback"])
async def test_checked_bytes_and_placement_budget(monkeypatch, tmp_path, strategy):
    ctx = images._EmbedContext(
        paper_id="r",
        paper_text="## History\n\nThe ziggurat of Ur.",
        image_candidate_pool={},
        angles=[],
        registry=None,
        paper_dir=tmp_path,
        client=None,
        max_images=1,
    )
    ctx.section_fallback_counts["History"] = 2
    opp = {
        "paragraph_index": 1,
        "paragraph_text": "The ziggurat of Ur.",
        "keyword": "Ur",
        "section": "History",
        "search_query": "ziggurat Ur",
        "what_image_must_show": "ziggurat",
    }
    candidate = ImageCandidate("https://example.org/a", "museum", "ziggurat")
    monkeypatch.setattr(images, "fetch_candidates", AsyncMock(return_value=[candidate]))
    monkeypatch.setattr(images, "metadata_gate_passes", lambda *args: True)
    monkeypatch.setattr(images, "_claim_image_content", lambda *args: True)
    monkeypatch.setattr(images, "insert_image_after_paragraph", lambda *a: ("Updated", strategy))
    bodies = iter([b"checked", b"changed"])

    async def download(cand, path):
        path.write_bytes(next(bodies))
        return True

    judge = Mock(return_value='{"verdict":"meaningful","match":"exact"}')
    monkeypatch.setattr(images, "minimax_vlm", judge)
    monkeypatch.setattr(images, "download_candidate", download)
    result = await images._process_one_opportunity(ctx, opp, SimpleNamespace())
    assert judge.call_args.args[1] == b"checked"
    assert ctx.images_placed == len(result)
    if strategy == "exact":
        assert len(result) == 1
        assert result[0]["verified"]
        assert (tmp_path / "p1_Ur.jpg").read_bytes() == b"checked"
    else:
        assert not result
        assert not list(tmp_path.iterdir())
