# SPDX-License-Identifier: AGPL-3.0-only
"""Groups that share an item name one discovery: every video stays a source, once."""

import json
from itertools import permutations
from types import SimpleNamespace

import pytest

from pipeline.lyra import article_generator as articles


def _items(*significances):
    return [
        {
            "headline": f"Story {i}",
            "facts": [f"Finding {i}"],
            "significance": significance,
            "video_id": f"video{i}",
            "video_title": f"Title {i}",
            "channel_name": f"Channel {i}",
            "timestamp_seconds": i,
        }
        for i, significance in enumerate(significances)
    ]


def _cluster(monkeypatch, items, clusters):
    answer = SimpleNamespace(text=json.dumps({"clusters": clusters, "reasoning": "same find"}))
    monkeypatch.setattr(articles, "call_api", lambda **kwargs: answer)
    return articles._cluster_related_items(items, articles.LyraSettings())


def _videos(stories):
    return sorted(
        source["video_id"]
        for story in stories
        for source in (story, *story.get("merged_sources", []))
    )


@pytest.mark.parametrize(
    "clusters",
    [
        [[0, 1], [1, 2]],  # the runner-up of one group wins the next
        [[0, 1], [0, 2]],  # one winner in two groups
        [[0, 1], [2, 1]],  # one runner-up in two groups
    ],
)
def test_groups_sharing_an_item_keep_every_source_once(monkeypatch, clusters):
    for order in permutations(clusters):
        stories = _cluster(monkeypatch, _items(8, 6, 4, 3), list(order))
        assert [s["headline"] for s in stories] == ["Story 0", "Story 3"]
        assert _videos(stories) == ["video0", "video1", "video2", "video3"]
        # One discovery with corroboration earns the boost once.
        assert stories[0]["significance"] == 9


def test_a_later_group_joins_two_earlier_ones(monkeypatch):
    stories = _cluster(monkeypatch, _items(8, 6, 7, 5), [[0, 1], [2, 3], [1, 3]])
    assert [s["headline"] for s in stories] == ["Story 0"]
    assert _videos(stories) == ["video0", "video1", "video2", "video3"]


def test_a_fact_told_twice_is_credited_once(monkeypatch):
    items = _items(8, 6, 4)
    items[2]["facts"] = ["finding 1", "Finding 2"]
    [story] = _cluster(monkeypatch, items, [[0, 1], [0, 2]])
    assert [s["facts"] for s in story["merged_sources"]] == [["Finding 1"], ["Finding 2"]]


def test_groups_without_a_shared_item_stay_apart(monkeypatch):
    stories = _cluster(monkeypatch, _items(8, 6, 7, 5), [[0, 1], [2, 3]])
    assert [s["headline"] for s in stories] == ["Story 0", "Story 2"]
    assert [[m["video_id"] for m in s["merged_sources"]] for s in stories] == [
        ["video1"],
        ["video3"],
    ]
    assert [s["significance"] for s in stories] == [9, 8]
