# SPDX-License-Identifier: AGPL-3.0-only
"""The dated site files: written once, read the same way by the page, the pins and the compare."""

import json
import threading
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import sites
from api.routes import snapshots as files
from api.services.jwt_auth import require_founder
from pipeline.database import get_db
from pipeline.static_exporter import write_file_snapshot
from tests.fake_sql import RecordingSession

OLD, NEW = "2026-09-23_120000", "2026-12-29_120000"
GATE = {"id": "a", "n": "Gate", "la": 1.0, "lo": 2.0, "s": "ancient_nerds"}
#: A site whose hero and links never change. It shows that its file records these fields.
WALL = {
    **GATE,
    "id": "b",
    "n": "Wall",
    "hu": "https://example.org/wall.jpg",
    "ha": "https://example.org/wall",
}
MUSEUM = {"url": "https://www.example.org/museum", "title": "Museum"}
MUSEUM_LINK = {
    "u": "https://www.example.org/museum",
    "t": "Museum",
    "d": "example.org",
    "k": "museum",
}
REGISTER = {"url": "https://example.net/entry", "title": None}
REGISTER_LINK = {"u": "https://example.net/entry", "t": "", "d": "example.net", "k": "article"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "SNAPSHOTS_DIR", tmp_path)
    monkeypatch.setattr(files, "MANIFEST_PATH", tmp_path / "manifest.json")
    files._compute_diff.cache_clear()
    monkeypatch.setattr(files, "cache_delete_pattern", lambda pattern: 0)
    app = FastAPI()
    app.include_router(files.router, prefix="/snapshots")
    app.include_router(sites.router, prefix="/sites")
    app.dependency_overrides[require_founder] = lambda: SimpleNamespace(username="tester")
    app.dependency_overrides[get_db] = lambda: RecordingSession()
    return app


@pytest.fixture
def compare(app, tmp_path):
    client = TestClient(app)

    def run(old, new):
        for date, rows in ((OLD, old), (NEW, new)):
            (tmp_path / f"{date}.json").write_text(json.dumps({"sites": rows}), encoding="utf-8")
        reply = client.get(f"/snapshots/diff?from={OLD}&to={NEW}")
        assert reply.status_code == 200, reply.text
        return reply.json()

    return run


@pytest.mark.parametrize(
    "before,after,fields",
    [
        (
            {"hu": "https://example.org/1.jpg"},
            {"hu": "https://example.org/2.jpg"},
            {"Hero URL": ("https://example.org/1.jpg", "https://example.org/2.jpg")},
        ),
        (
            {"ha": "https://example.org/credit"},
            {},
            {"Hero Attribution URL": ("https://example.org/credit", "")},
        ),
        (
            {"rf": [MUSEUM_LINK]},
            {"rf": [MUSEUM_LINK, REGISTER_LINK]},
            {
                "Reference Links": (
                    "Museum https://www.example.org/museum",
                    "https://example.net/entry; Museum https://www.example.org/museum",
                )
            },
        ),
    ],
    ids=["hero", "credit", "links"],
)
def test_a_changed_hero_credit_or_link_is_a_changed_site(compare, before, after, fields):
    wall = {**WALL, "rf": [MUSEUM_LINK]}
    diff = compare([{**GATE, **before}, wall], [{**GATE, **after}, wall])
    assert [(site["id"], site["fields"]) for site in diff["changed"]] == [
        ("a", {name: {"from": old, "to": new} for name, (old, new) in fields.items()})
    ]
    assert diff["summary"]["fields"] == dict.fromkeys(fields, 1)


def test_the_same_links_in_the_old_and_the_new_format_are_no_change(compare):
    old = {**WALL, "rl": [REGISTER, MUSEUM]}
    new = {**WALL, "rf": [MUSEUM_LINK, REGISTER_LINK]}
    assert compare([old], [new])["changed"] == []


def test_a_file_that_never_recorded_a_field_shows_no_change_of_it(compare):
    """Files of early 2026 hold no hero, credit or link of any site. That is not "had none"."""
    new = [{**GATE, "d": "A gate."}, {**WALL, "rf": [MUSEUM_LINK]}]
    diff = compare([GATE, {**GATE, "id": "b", "n": "Wall"}], new)
    assert diff["summary"]["fields"] == {"Description": 1}
    assert [site["id"] for site in diff["changed"]] == ["a"]


def test_links_of_an_old_file_reach_the_page_and_the_pinned_map(app, tmp_path, monkeypatch):
    (tmp_path / f"{OLD}.json").write_text(
        json.dumps({"sites": [{**GATE, "rl": [MUSEUM, REGISTER]}]}), encoding="utf-8"
    )
    monkeypatch.setattr(files, "get_active_pins", lambda db: {"ancient_nerds": OLD})
    monkeypatch.setattr(sites, "cache_get_bytes", lambda key: None)
    monkeypatch.setattr(sites, "cache_set_bytes", lambda key, data, ttl: True)
    monkeypatch.setattr(sites._heavy_limiter, "check", lambda ip: True)
    client = TestClient(app)
    # The old files never recorded the kind of a link.
    links = [{k: v for k, v in link.items() if k != "k"} for link in (MUSEUM_LINK, REGISTER_LINK)]
    for url in (f"/snapshots/{OLD}.json", "/sites/all?source=ancient_nerds"):
        assert client.get(url).json()["sites"] == [{**GATE, "rf": links}]


def test_a_new_file_holds_the_links_as_the_live_list_sends_them(tmp_path, monkeypatch):
    def link(url, title, metadata):
        return {"url": url, "title": title, "metadata": metadata}

    columns = {
        "source_id": "ancient_nerds",
        "name": "Gate",
        "lat": 1.0,
        "lon": 2.0,
        "created_at": datetime(2026, 1, 1),
        "edited_by": "initial",
    }
    empty = dict.fromkeys(
        "site_type period_start period_end period_name country description thumbnail_url "
        "source_url hero_url hero_attribution_url".split()
    )
    row = SimpleNamespace(
        id="a",
        reference_links=[
            link(MUSEUM["url"], "Museum", {"domain": "example.org", "link_type": "museum"}),
            link(REGISTER["url"], None, {"domain": "example.net"}),
        ],
        **columns,
        **empty,
    )
    key = write_file_snapshot(RecordingSession({"FROM unified_sites us": [row]}), tmp_path)
    monkeypatch.setattr(files, "SNAPSHOTS_DIR", tmp_path)
    [site] = files.load_snapshot(key)["sites"]
    assert site["rf"] == [MUSEUM_LINK, REGISTER_LINK]
    assert "rl" not in site

    live = RecordingSession(
        {
            "FROM unified_sites us": [
                SimpleNamespace(
                    id="a",
                    card_description=None,
                    confidence_score=None,
                    raw_data=None,
                    updated_at=None,
                    last_audited=None,
                    **columns,
                    **empty,
                )
            ],
            "FROM site_content_links": [
                SimpleNamespace(
                    site_id="a",
                    content_url=entry["url"],
                    title=entry["title"],
                    link_metadata=entry["metadata"],
                )
                for entry in row.reference_links
            ],
        }
    )
    plan = sites._SourcePlan({"ancient_nerds"}, {}, ["ancient_nerds"])
    [current] = sites._build_sites_payload(live, plan, None, None, 0, 10)["sites"]
    assert current["rf"] == site["rf"]


async def test_reading_snapshot_files_does_not_block_the_event_loop(app, tmp_path, monkeypatch):
    for date in (OLD, NEW):
        (tmp_path / f"{date}.json").write_text(json.dumps({"sites": [GATE]}), encoding="utf-8")
    (tmp_path / "manifest.json").write_text(
        json.dumps({"snapshots": [{"date": NEW}]}), encoding="utf-8"
    )
    threads = []
    for name in ("_read_manifest", "load_snapshot"):
        read = getattr(files, name)

        def recorded(*args, read=read):
            threads.append(threading.get_ident())
            return read(*args)

        monkeypatch.setattr(files, name, recorded)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        replies = [
            await client.get("/snapshots/"),
            await client.get(f"/snapshots/diff?from={OLD}&to=latest"),
            await client.get(f"/snapshots/{OLD}.json"),
            await client.put("/snapshots/pins/ancient_nerds", json={"snapshot_date": OLD}),
        ]
    assert [reply.status_code for reply in replies] == [200] * 4
    assert len(threads) == 6
    assert threading.get_ident() not in threads
