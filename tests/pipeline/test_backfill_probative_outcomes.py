# SPDX-License-Identifier: AGPL-3.0-only
"""A damaged stored paper must stand out from a valid paper that simply got no image."""

import json
import logging
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from pipeline.lyra import backfill_probative_images as backfill

REPORT = "# Paper\n\nDetails of the dig."
CURATED = json.dumps({"report": REPORT, "published_report": "# Paper\n\nReviewed text."})
EMPTY = json.dumps({"report": REPORT})


@pytest.fixture
def papers(monkeypatch):
    """Stored papers by slug. The search finds no image for any of them."""
    stored = {}
    monkeypatch.setattr(
        backfill,
        "_fetch_papers",
        lambda _slug: [
            {"slug": slug, "id": slug, "question": "Where?", "result_json": payload}
            for slug, payload in stored.items()
        ],
    )
    monkeypatch.setattr(backfill, "engine", MagicMock())
    monkeypatch.setattr(backfill, "write_unjournalled_result", Mock())
    monkeypatch.setattr(
        backfill, "embed_probative_images", AsyncMock(return_value=(REPORT, [], {}, {}, {}))
    )
    return stored


def _errors(caplog):
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.mark.parametrize(
    "damaged",
    ["{", "[]", "{}", None, '{"report": 1}', '{"report": "Text", "published_report": 2}'],
)
async def test_a_damaged_record_is_reported_apart_from_valid_papers(papers, caplog, damaged):
    papers.update({"curated": CURATED, "broken": damaged, "no-candidate": EMPTY})
    with caplog.at_level(logging.INFO):
        assert await backfill.backfill(None, apply=True, process_all=True) == 1
    [error] = _errors(caplog)
    assert "broken" in error
    assert "Invalid stored papers: 1" in caplog.text
    assert "Left without new images: 2" in caplog.text
    # The papers after the damaged one still had their turn.
    assert backfill.embed_probative_images.await_args.kwargs["paper_id"] == "no-candidate"


async def test_valid_papers_without_a_new_image_are_no_error_record(papers, caplog):
    papers.update({"curated": CURATED, "no-candidate": EMPTY})
    with caplog.at_level(logging.INFO):
        await backfill.backfill(None, apply=True, process_all=True)
    assert _errors(caplog) == []
    assert "Invalid stored papers: 0" in caplog.text
