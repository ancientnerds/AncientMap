# SPDX-License-Identifier: AGPL-3.0-only
"""The hourly cycle reports only distinct URLs accepted by IndexNow."""

from contextlib import nullcontext
from unittest.mock import patch

import httpx

from pipeline import indexnow


def test_changed_and_retired_sites_share_one_announced_hub(monkeypatch):
    monkeypatch.setattr(indexnow, "get_session", lambda: nullcontext(None))
    monkeypatch.setattr(indexnow, "recent_public_paths", lambda *_: ["/sites/a", "/sites/"])
    monkeypatch.setattr(indexnow, "recent_retired_paths", lambda *_: ["/sites/b", "/sites/"])
    with patch.object(indexnow.httpx, "post", return_value=httpx.Response(202)) as post:
        assert indexnow.submit_recent() == 3
    assert len(post.call_args.kwargs["json"]["urlList"]) == 3


def test_failed_batches_do_not_count_as_announced_or_stop_the_cycle(monkeypatch):
    monkeypatch.setattr(indexnow, "get_session", lambda: nullcontext(None))
    monkeypatch.setattr(
        indexnow, "recent_public_paths", lambda *_: [f"/sites/{n}" for n in range(7)]
    )
    monkeypatch.setattr(indexnow, "recent_retired_paths", lambda *_: [])
    monkeypatch.setattr(indexnow, "CHUNK", 2)
    responses = [
        httpx.Response(200),
        httpx.Response(422),
        httpx.ConnectError("down"),
        httpx.Response(202),
    ]
    with patch.object(indexnow.httpx, "post", side_effect=responses) as post:
        assert indexnow.submit_recent() == 3
    assert post.call_count == len(responses)
