"""The machine's one web queue (`web_queue.py`) and page store (`web_store.py`).

No request leaves this machine: the hosts are an `httpx.MockTransport`, or a server on localhost where
real processes share one queue. The clock is a list where a test would otherwise wait for minutes."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
REMEDIATION = ROOT / "scripts" / "remediation"
for _path in (str(ROOT), str(REMEDIATION)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import quote_check  # noqa: E402
import research_web  # noqa: E402
import web_client as WC  # noqa: E402
import web_queue as WQ  # noqa: E402
import web_rules as WR  # noqa: E402
import web_server as WV  # noqa: E402
import web_store as WS  # noqa: E402
from acceptance import judge as AJ  # noqa: E402
from census.fetch import Fetcher  # noqa: E402
from fields import handoff as HO  # noqa: E402
from fields import harvest as FH  # noqa: E402
from l5 import handoff as L5H  # noqa: E402
from l5 import web as L5  # noqa: E402
from mechanical import plan as MP  # noqa: E402
from mechanical import scope_review as SR  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402
from phase3 import fetch_stage as F  # noqa: E402
from wc import answers as A  # noqa: E402

ARTICLE = "https://en.wikipedia.org/wiki/Stonehenge"
MUSEUM = "https://museum.example.org/stones"
GONE = "https://museum.example.org/gone"
HTML = "<html><title>t</title><p>The ring was raised in  2500 BC[2] by its builders.</p></html>"
Handler = Callable[[httpx.Request], httpx.Response]


class Clock:
    """A clock that only a sleep moves."""

    def __init__(self) -> None:
        self.now = 1_000_000.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class Web:
    """The other end: it records what it was asked and answers with `handler`."""

    def __init__(self, handler: Handler | None = None) -> None:
        self.asked: list[httpx.Request] = []
        self.handler = handler or (lambda _: httpx.Response(200, html=HTML))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        return self.handler(request)

    @property
    def urls(self) -> list[str]:
        return [str(r.url) for r in self.asked]


def client_on(root: Path, web: Handler, clock: Clock | None = None, wait: float = 600.0) -> Any:
    client = WS.StoreClient(root=root, wire=httpx.MockTransport(web), wait_seconds=wait)
    if clock is not None:
        client.queue._clock = client._transport._clock = clock.time
        client.queue._sleep = clock.sleep
    return client


def bodies(root: Path) -> list[Path]:
    return sorted((root / WS.PAGES).rglob("*.body.gz"))


# ------------------------------------------------------------------------------ the store
class TestTheStore:
    def test_a_page_is_fetched_once_and_served_from_the_store_after(self, tmp_path: Path) -> None:
        web = Web()
        with client_on(tmp_path, web) as first:
            assert first.get(MUSEUM).text == HTML
        with client_on(tmp_path, web) as second:
            again = second.get(MUSEUM + "#top")
        assert web.urls == [MUSEUM]
        assert again.status_code == 200 and again.text == HTML and str(again.url) == MUSEUM
        assert again.headers["Content-Type"].startswith("text/html")

    def test_the_record_names_the_fetch_and_the_body_is_gzipped(self, tmp_path: Path) -> None:
        with client_on(tmp_path, Web()) as client:
            client.get(MUSEUM)
        (body,) = bodies(tmp_path)
        record = json.loads(body.with_name(body.name.replace(".body.gz", ".json")).read_text())
        assert gzip.decompress(body.read_bytes()) == HTML.encode()
        assert record["url"] == record["final_url"] == MUSEUM and record["status"] == 200
        assert record["body_sha256"] == hashlib.sha256(HTML.encode()).hexdigest()

    def test_a_large_pdf_is_kept_as_the_text_the_quote_check_reads(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pdf = b"%PDF-1.4 " + b"x" * WS.TEXT_ONLY_BYTES
        monkeypatch.setattr(WS.Q, "pdftotext", lambda body: "The  ring\nwas raised [2] \u00e9.")
        kind = "application/pdf"
        web = Web(lambda _: httpx.Response(200, headers={"Content-Type": kind}, content=pdf))
        with client_on(tmp_path, web) as client:
            answers = [client.get(MUSEUM), client.get(MUSEUM)]
        assert web.urls == [MUSEUM] and not bodies(tmp_path)
        (path,) = (tmp_path / WS.PAGES).rglob("*.json")
        record = json.loads(path.read_text())
        assert record["content_type"] == kind and record["bytes"] == len(pdf)
        assert record["body_sha256"] == hashlib.sha256(pdf).hexdigest()
        as_pdf = WS.Q.page_source(kind, pdf, WS.Q.pdftotext).texts[0][1]
        for answer in answers:
            read = WS.Q.page_source(answer.headers["Content-Type"], answer.content)
            assert read.texts[0][1] == as_pdf == "The ring was raised \u00e9."
        next((tmp_path / WS.PAGES).rglob("*.text.gz")).write_bytes(gzip.compress(b"other"))
        with client_on(tmp_path, web) as client, pytest.raises(WS.StoreError, match="its record"):
            client.get(MUSEUM)

    @pytest.mark.parametrize("why", ["small", "unreadable", "too slow"])
    def test_a_pdf_without_a_kept_text_keeps_its_body(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
    ) -> None:
        def fail(body: bytes) -> str:
            raise (
                WS.Q.PdfUnreadable("exit 1")
                if why == "unreadable"
                else (subprocess.TimeoutExpired("pdftotext", 300))
            )

        monkeypatch.setattr(WS.Q, "pdftotext", fail)
        pdf = b"%PDF-1.4 " + b"x" * (10 if why == "small" else WS.TEXT_ONLY_BYTES)
        web = Web(lambda _: httpx.Response(200, content=pdf, headers={"Content-Type": "a/b"}))
        with client_on(tmp_path, web) as client:
            assert client.get(MUSEUM).content == client.get(MUSEUM).content == pdf
        assert len(bodies(tmp_path)) == 1

    def test_slim_turns_the_large_pdfs_kept_before_into_text(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        noise = os.urandom(WS.TEXT_ONLY_BYTES)
        served = {
            "/big.pdf": ("application/pdf", b"%PDF-1.4 " + noise),
            "/bad.pdf": ("application/pdf", b"%PDF-1.4 bad" + noise),
            "/big.txt": ("text/plain; charset=latin-1", noise),
            "/small": ("text/plain", b"x"),
        }

        def handler(request: httpx.Request) -> httpx.Response:
            kind, body = served[request.url.path]
            return httpx.Response(200, headers={"Content-Type": kind}, content=body)

        def text(body: bytes) -> str:
            if body.startswith(b"%PDF-1.4 bad"):
                raise WS.Q.PdfUnreadable("exit 1")
            return "its text"

        web = Web(handler)
        monkeypatch.setattr(WS.Q, "pdftotext", text)
        urls = [f"https://example.org{path}" for path in served]
        with client_on(tmp_path, web) as client:
            with monkeypatch.context() as before:
                before.setattr(WS, "TEXT_ONLY_BYTES", 10**9)
                for url in urls:
                    client.get(url)
            assert len(bodies(tmp_path)) == 4
            found = WS.slim(tmp_path)
            assert found["kept_as_text"] == found["pdf_kept_whole"] == 1
            assert found["freed_bytes"] > WS.TEXT_ONLY_BYTES
            assert len(bodies(tmp_path)) == 3
            assert client.get(urls[0]).text == "its text"
            assert [client.get(url).content for url in urls[1:]] == [
                served[path][1] for path in list(served)[1:]
            ]
        assert len(web.asked) == 4
        assert WS.slim(tmp_path)["kept_as_text"] == 0

    def test_a_body_that_is_not_its_record_s_is_refused(self, tmp_path: Path) -> None:
        with client_on(tmp_path, Web()) as client:
            client.get(MUSEUM)
            bodies(tmp_path)[0].write_bytes(gzip.compress(b"other"))
            with pytest.raises(WS.StoreError, match="not the body its record names"):
                client.get(MUSEUM)

    @pytest.mark.parametrize("status", [301, 403, 404, 500, 503])
    def test_only_a_200_is_kept(self, tmp_path: Path, status: int) -> None:
        web = Web(lambda _: httpx.Response(status, html="refused"))
        with client_on(tmp_path, web, Clock()) as client:
            assert client.get(MUSEUM).status_code == status
            client.get(MUSEUM)
        assert len(web.asked) == 2 and not bodies(tmp_path)

    def test_a_transport_failure_is_not_kept(self, tmp_path: Path) -> None:
        def fail(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("no route", request=request)

        with client_on(tmp_path, Web(fail), Clock()) as client:
            with pytest.raises(httpx.ConnectError):
                client.get(MUSEUM)
        assert not bodies(tmp_path)

    @pytest.mark.parametrize(
        "headers",
        [
            {"Content-Type": "image/jpeg"},
            {"Content-Type": "application/zip"},
            {"Content-Type": "application/octet-stream"},
            {"Content-Type": "text/html", "MediaWiki-API-Error": "maxlag"},
        ],
        ids=["a picture", "an archive", "a download", "an API error"],
    )
    def test_a_200_that_is_no_page_is_not_kept(self, tmp_path: Path, headers: Any) -> None:
        web = Web(lambda _: httpx.Response(200, headers=headers, content=b"x"))
        with client_on(tmp_path, web, Clock()) as client:
            assert client.get(MUSEUM).status_code == 200
        assert not bodies(tmp_path)

    @pytest.mark.parametrize(
        ("kind", "body"),
        [
            ("application/json", b"{}"),
            ("application/ld+json; charset=utf-8", b"{}"),
            ("text/plain", b"x"),
            ("application/xhtml+xml", b"<p>x</p>"),
            ("application/octet-stream", b"%PDF-1.4 x"),
        ],
    )
    def test_what_the_quote_check_can_read_is_kept(
        self, tmp_path: Path, kind: str, body: bytes
    ) -> None:
        web = Web(lambda _: httpx.Response(200, headers={"Content-Type": kind}, content=body))
        with client_on(tmp_path, web, Clock()) as client:
            client.get(MUSEUM)
        assert len(bodies(tmp_path)) == 1

    @pytest.mark.parametrize("damage", ["cut body", "zeroed body", "zeroed record", "no body"])
    def test_a_file_a_crash_damaged_is_named_with_the_way_out(
        self, tmp_path: Path, damage: str
    ) -> None:
        with client_on(tmp_path, Web(), Clock()) as client:
            client.get(MUSEUM)
            (body,) = bodies(tmp_path)
            record = body.with_name(body.name.replace(".body.gz", ".json"))
            if damage == "no body":
                body.unlink()
            elif damage == "cut body":
                body.write_bytes(body.read_bytes()[:-12])
            else:
                path = body if damage == "zeroed body" else record
                path.write_bytes(bytes(path.stat().st_size))
            with pytest.raises(WS.StoreError, match=f"refresh --url '{re.escape(MUSEUM)}'"):
                client.get(MUSEUM)
            client.refresh(MUSEUM)
            assert client.get(MUSEUM).text == HTML

    def test_a_run_s_record_of_a_kept_page_names_the_fetch_not_the_reading(
        self, tmp_path: Path
    ) -> None:
        with client_on(tmp_path / "s", Web(), Clock()) as client:
            for run in ("first", "second"):
                Q.collect([MUSEUM], tmp_path / run, client, now=lambda run=run: f"now of {run}")
            (body,) = bodies(tmp_path / "s")
            record = json.loads(body.with_name(body.name.replace(".body.gz", ".json")).read_text())
            url = f"{Q.url_key(MUSEUM)}.json"
            first, second = (
                json.loads((tmp_path / run / url).read_text())["fetched_at"]
                for run in ("first", "second")
            )
            assert first == second == record["fetched_at"]
            assert FH.get_page(client, MUSEUM)["fetched_at"] == record["fetched_at"]

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.invalid:abc/",
            "https://exam\u200bple.invalid/",
            "https://example.invalid/a\x7fb",
            "https://xn--a.invalid/",
            "https://-é.invalid/",
        ],
    )
    def test_a_url_no_request_can_be_sent_to_is_that_page_s_failed_fetch(
        self, tmp_path: Path, url: str
    ) -> None:
        web = Web()
        with client_on(tmp_path / "s", web, Clock()) as client:
            Q.collect(
                [url, MUSEUM], tmp_path / "run", client, now=lambda: "now", errors=A.FETCH_ERRORS
            )
            with pytest.raises(httpx.UnsupportedProtocol):
                client.refresh(url)
        record = json.loads((tmp_path / "run" / f"{Q.url_key(url)}.json").read_text())
        assert record["status"] is None and "UnsupportedProtocol" in record["error"]
        assert web.urls == [MUSEUM]

    def test_a_query_takes_its_turn_and_is_never_kept(self, tmp_path: Path) -> None:
        web = Web(lambda _: httpx.Response(200, json={"n": 1}))
        with client_on(tmp_path, web, Clock()) as client:
            for _ in range(2):
                client.get("https://en.wikipedia.org/w/api.php", params={"titles": "A"})
                client.post("https://en.wikipedia.org/w/api.php", data={"titles": "A"})
            assert client.queue.status()["wikimedia_last_hour"] == 4
        assert len(web.asked) == 4 and not bodies(tmp_path)

    def test_one_article_has_one_key_however_it_is_written(self) -> None:
        plain = "https://en.wikipedia.org/wiki/Göbekli_Tepe"
        assert WS.page_url(plain + "#Dating") == WS.page_url(
            "https://en.wikipedia.org/wiki/G%C3%B6bekli_Tepe"
        )
        assert WS.page_url("https://a.org/x?a=1&amp;b=2") == "https://a.org/x?a=1&b=2"

    def test_a_second_reader_waits_for_the_first_ones_fetch_and_reads_it(
        self, tmp_path: Path
    ) -> None:
        read: list[str] = []

        def answer(request: httpx.Request) -> httpx.Response:
            """The page comes only once the second reader waits for it."""
            second.start()
            until = time.monotonic() + 20
            while not one.queue.status()["waiting"]:
                assert time.monotonic() < until, "the second reader does not wait for the page"
                time.sleep(0.02)
            return httpx.Response(200, html=HTML)

        web = Web(answer)
        with client_on(tmp_path, web) as one, client_on(tmp_path, web) as two:
            second = threading.Thread(target=lambda: read.append(two.get(MUSEUM).text))
            assert one.get(MUSEUM).text == HTML
            second.join(20)
        assert read == [HTML] and web.urls == [MUSEUM]

    def test_refresh_adds_a_version_and_keeps_the_one_before(self, tmp_path: Path) -> None:
        texts = iter(["<p>old text</p>", "<p>new text</p>"])
        web = Web(lambda _: httpx.Response(200, html=next(texts)))
        with client_on(tmp_path, web, Clock()) as client:
            client.get(MUSEUM)
            client.refresh(MUSEUM)
            assert "new text" in client.get(MUSEUM).text
        assert len(web.asked) == 2 and len(bodies(tmp_path)) == 2

    def test_a_redirect_is_followed_and_told_again_from_the_store(self, tmp_path: Path) -> None:
        def move(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/old":
                return httpx.Response(302, headers={"Location": MUSEUM})
            return httpx.Response(200, html=HTML)

        old = "https://museum.example.org/old"
        with client_on(tmp_path, Web(move), Clock()) as client:
            fresh, kept = FH.get_page(client, old), FH.get_page(client, old)
        assert fresh.pop("fetched_at") and kept.pop("fetched_at")
        assert fresh == kept and kept["hops"] == [old] and kept["final_url"] == MUSEUM


# ------------------------------------------------------------------------------ the queue
class TestTheQueue:
    def test_all_wikimedia_hosts_are_one_queue_and_every_other_host_its_own(self) -> None:
        for host in ("en.wikipedia.org", "upload.wikimedia.org", "www.wikidata.org",
                     "query.wikidata.org", "de.wikisource.org"):  # fmt: skip
            assert WQ.queue_of(host) == WQ.WIKIMEDIA
        assert WQ.queue_of("notwikipedia.org") == "notwikipedia.org"
        assert WQ.queue_of("Museum.example.org") == "museum.example.org"

    @pytest.mark.parametrize(
        ("urls", "queue"),
        [
            (["https://en.wikipedia.org/w/api.php?a=1", "https://en.wikipedia.org/w/index.php?b=1",
              "https://www.wikidata.org/wiki/Special:Search",
              "https://en.wikipedia.org/wiki/A?action=raw"], WQ.WIKIMEDIA),
            (["https://upload.wikimedia.org/a.jpg", "https://upload.wikimedia.org/b.jpg"],
             WQ.WIKIMEDIA_MEDIA),
        ],
        ids=["the rest", "files"],
    )  # fmt: skip
    def test_the_turns_of_a_wikimedia_queue_keep_its_published_pace(
        self, tmp_path: Path, urls: list[str], queue: str
    ) -> None:
        """Below 5 requests a second and 200 a minute, over all its sites, one at a time."""
        assert {WQ.queue_for(httpx.URL(url)) for url in urls} == {queue}
        clock, at = Clock(), []
        web = Web(lambda _: (at.append(clock.now), httpx.Response(200, html=HTML))[1])
        with client_on(tmp_path, web, clock) as one, client_on(tmp_path, web, clock) as two:
            for number, url in enumerate(urls):
                (one, two)[number % 2].get(url)
        gaps = [round(b - a, 3) for a, b in zip(at, at[1:], strict=False)]
        assert len(gaps) == len(urls) - 1 and all(0.4 <= gap < 1.0 for gap in gaps)
        assert 60 / WQ.WIKIMEDIA_INTERVAL_SECONDS < 200

    def test_a_page_has_its_own_one_of_three_queues(self, tmp_path: Path) -> None:
        """At most three pages at a time and 7.5 a second; Wikimedia allows 10 and 20."""
        assert len(WQ.WIKIMEDIA_PAGES) == 3
        urls = [f"https://en.wikipedia.org/wiki/A{number}" for number in range(60)]
        urls += ["https://commons.wikimedia.org/wiki/File:A.jpg", "https://de.wikipedia.org/wiki/B"]
        urls += [f"https://www.wikidata.org/wiki/Special:EntityData/Q{n}.json" for n in range(9)]
        queues = [WQ.queue_for(httpx.URL(url)) for url in urls]
        assert set(queues) == set(WQ.WIKIMEDIA_PAGES)
        assert queues == [WQ.queue_for(httpx.URL(url)) for url in urls]
        one_queue = [url for url, queue in zip(urls, queues, strict=True) if queue == queues[0]]
        clock, at = Clock(), []
        web = Web(lambda _: (at.append(clock.now), httpx.Response(200, html=HTML))[1])
        with client_on(tmp_path, web, clock) as client:
            for url in one_queue[:3]:
                client.get(url)
        gaps = [round(b - a, 3) for a, b in zip(at, at[1:], strict=False)]
        assert all(0.4 <= gap < 1.0 for gap in gaps)

    def test_a_page_does_not_wait_for_the_api_but_a_throttle_stops_both(
        self, tmp_path: Path
    ) -> None:
        clock = Clock()
        api = "https://en.wikipedia.org/w/api.php?a="
        answers = iter([200, 200, 429, 200])
        web = Web(lambda _: httpx.Response(next(answers), html=HTML))
        with client_on(tmp_path, web, clock) as client:
            client.get(api + "1")
            client.get(ARTICLE)
            assert clock.now == 1_000_000.0
            client.get(api + "2")  # throttled, and asked again after the stop
            assert clock.now >= 1_000_000 + WQ.DEFAULT_BLOCK_SECONDS
            assert client.queue.status()["wikimedia_last_hour"] == 4
            with sqlite3.connect(client.queue.path) as db:
                stops = dict(
                    db.execute(
                        "SELECT queue, blocked_until FROM turns WHERE queue LIKE 'wikimedia%'"
                    )
                )
        assert set(stops) == {WQ.WIKIMEDIA, WQ.WIKIMEDIA_MEDIA, *WQ.WIKIMEDIA_PAGES}
        assert set(stops.values()) == {1_000_000 + WQ.DEFAULT_BLOCK_SECONDS + 0.4}

    @pytest.mark.parametrize(("took", "rest"), [(0.9, 0.0), (1.2, 5.0)])
    def test_after_an_answer_the_api_was_slow_with_it_rests(
        self, tmp_path: Path, took: float, rest: float
    ) -> None:
        clock, at = Clock(), []

        def web(request: httpx.Request) -> httpx.Response:
            at.append(clock.now)
            clock.sleep(3.0)  # a busy machine's connection is no work of the server
            return httpx.Response(200, html=HTML, extensions={"server_seconds": took})

        with client_on(tmp_path, web, clock) as client:
            for number in range(2):
                client.get(f"https://www.wikidata.org/w/api.php?a={number}")
        assert at[1] - at[0] == pytest.approx(3.0 + rest, abs=0.2)

    def test_another_host_does_not_wait_for_wikimedia(self, tmp_path: Path) -> None:
        clock = Clock()
        with client_on(tmp_path, Web(), clock) as client:
            client.get(ARTICLE)
            client.get(MUSEUM)
        assert clock.now == 1_000_000.0

    @pytest.mark.parametrize(
        "answer",
        [
            httpx.Response(429, headers={"Retry-After": "90"}),
            httpx.Response(503, headers={"Retry-After": "90"}),
            httpx.Response(200, headers={"Retry-After": "90"}, json={"error": "maxlag"}),
        ],
        ids=["429", "503", "maxlag with 200"],
    )
    def test_a_retry_after_stops_the_machine_and_the_page_is_asked_again(
        self, tmp_path: Path, answer: httpx.Response
    ) -> None:
        clock, at = Clock(), []

        def web(request: httpx.Request) -> httpx.Response:
            at.append(clock.now)
            return answer if len(at) == 1 else httpx.Response(200, html=HTML)

        with client_on(tmp_path, web, clock) as client:
            assert client.get(ARTICLE).text == HTML
            status = client.queue.status()
        assert at[1] - at[0] >= 90 and len(bodies(tmp_path)) == 1
        assert status["refusals_last_day"] == 1 and "wait 90 s" in status["last_refusals"][0]["why"]

    def test_the_robot_policy_403_is_a_throttle_and_a_plain_one_is_the_page_s(
        self, tmp_path: Path
    ) -> None:
        clock = Clock()
        answers = iter([httpx.Response(403, text="Please respect our robot policy"),
                        httpx.Response(200, html=HTML), httpx.Response(403, text="no")])  # fmt: skip
        with client_on(tmp_path, lambda _: next(answers), clock) as client:
            assert client.get(ARTICLE).status_code == 200
            assert clock.now >= 1_000_000 + WQ.DEFAULT_BLOCK_SECONDS
            assert client.get(ARTICLE + "_2").status_code == 403

    def test_a_long_stop_ends_every_process_s_request_and_is_no_finding(
        self, tmp_path: Path
    ) -> None:
        clock = Clock()
        web = Web(lambda _: httpx.Response(429, headers={"Retry-After": "7200"}))
        pages = tmp_path / "pages"
        with client_on(tmp_path, web, clock) as one, client_on(tmp_path, web, clock) as two:
            for client in (one, two):
                with pytest.raises(WQ.WikimediaThrottled, match="THROTTLED, nothing was read"):
                    Q.collect([ARTICLE], pages, client, now=lambda: "now")
        assert len(web.asked) == 1 and not pages.exists()

    def test_another_host_s_429_is_its_answer_and_stops_only_that_host(
        self, tmp_path: Path
    ) -> None:
        clock = Clock()
        web = Web(lambda _: httpx.Response(429, headers={"Retry-After": "7200"}))
        with client_on(tmp_path, web, clock) as client:
            assert client.get(MUSEUM).status_code == 429
            with pytest.raises(WQ.HostThrottled):
                client.get(MUSEUM)
            assert issubclass(WQ.HostThrottled, httpx.HTTPError)
            assert client.queue.status()["queues"]["museum.example.org"]["stopped_until"]
        assert len(web.asked) == 1

    def test_a_retry_after_is_read_as_seconds_or_a_date(self) -> None:
        now = 1_798_761_600.0  # 2027-01-01T00:00:00Z
        assert WQ.retry_after(None, now) is None
        assert WQ.retry_after("12", now) == 12
        assert WQ.retry_after("Fri, 01 Jan 2027 00:02:00 GMT", now) == 120
        assert WQ.retry_after("soon", now) == WQ.DEFAULT_BLOCK_SECONDS

    def test_a_dead_holder_and_a_dead_waiter_stop_nobody_for_good(self, tmp_path: Path) -> None:
        clock = Clock()
        queue = WQ.Queue(tmp_path, clock=clock.time, sleep=clock.sleep)
        with queue.turn("h"):
            pass
        with queue._write() as db:  # what two killed processes leave behind
            db.execute(
                "UPDATE turns SET holder = 99, held_until = ?", (clock.now + WQ.LEASE_SECONDS,)
            )
            db.execute(
                "INSERT INTO waiting (queue, alive_until) VALUES ('h', ?)",
                (clock.now + WQ.WAITER_GRACE_SECONDS,),
            )
        before = clock.now
        with queue.turn("h"):
            assert WQ.LEASE_SECONDS <= clock.now - before < WQ.LEASE_SECONDS + 10

    def test_a_running_holder_is_waited_for(self, tmp_path: Path) -> None:
        queue, order = WQ.Queue(tmp_path), []

        def second() -> None:
            with queue.turn("h", interval=0.0):
                order.append("second")

        with queue.turn("h", interval=0.0):
            thread = threading.Thread(target=second)
            thread.start()
            time.sleep(0.3)
            assert queue.status()["queues"]["h"] == {
                "waiting": 1, "running": True, "stopped_until": None, "why": None}  # fmt: skip
            order.append("first")
        thread.join(10)
        assert order == ["first", "second"] and queue.status()["waiting"] == 0

    def test_the_turns_come_in_the_order_they_were_asked_for(self, tmp_path: Path) -> None:
        clock = Clock()
        queue = WQ.Queue(tmp_path, clock=clock.time, sleep=clock.sleep)
        with queue.turn("h"):
            pass
        with queue._write() as db:
            db.execute(
                "INSERT INTO waiting (queue, alive_until) VALUES ('h', ?)", (clock.now + 1e6,)
            )
        with pytest.raises(WQ.NoTurn, match=r"1 request\(s\) are ahead"):
            with queue.turn("h", wait_seconds=30):
                pass

    def test_a_clock_set_back_costs_one_interval_and_not_the_hour(self, tmp_path: Path) -> None:
        clock = Clock()
        queue = WQ.Queue(tmp_path, clock=clock.time, sleep=clock.sleep)
        with queue.turn("h"):
            pass
        clock.now -= 3600
        before = clock.now
        with queue.turn("h"):
            assert WQ.INTERVAL_SECONDS <= clock.now - before < 2 * WQ.INTERVAL_SECONDS
        with queue._write() as db:  # a holder killed before the clock was set back
            held_until = clock.now + WQ.LEASE_SECONDS
            db.execute("UPDATE turns SET holder = 99, held_until = ?", (held_until,))
        clock.now -= 3600
        before = clock.now
        with queue.turn("h"):
            assert clock.now - before < WQ.LEASE_SECONDS + 10

    def test_a_damaged_queue_file_is_named_and_may_be_deleted(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with client_on(tmp_path, Web(), Clock()) as client:
            client.get(MUSEUM)
        path = tmp_path / WQ.QUEUE_FILE
        path.write_bytes(bytes(100) + path.read_bytes()[100:])
        with client_on(tmp_path, Web(), Clock()) as client:
            assert client.get(MUSEUM).text == HTML  # the store answers without the queue
            with pytest.raises(WQ.QueueDamaged, match="delete it while nothing runs"):
                client.get(ARTICLE)
        assert WS.main(["--store", str(tmp_path), "status"]) == WS.EXIT_NOT_READ
        assert WQ.QUEUE_FILE in capsys.readouterr().err


# ------------------------------------------------------------------------------ real processes
class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


@pytest.fixture
def server() -> Iterator[tuple[str, list[tuple[float, str]]]]:
    """A server on localhost that notes when it was asked for what."""
    asked: list[tuple[float, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append((time.monotonic(), self.path))
            body = f"<p>page {self.path}</p>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: Any) -> None:
            pass

    http = _Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}", asked
    http.shutdown()
    http.server_close()


def start(code: str, *args: str) -> subprocess.Popen[str]:
    head = f"import sys; sys.path[:0] = [{str(ROOT)!r}, {str(REMEDIATION)!r}]\n"
    return subprocess.Popen(
        [sys.executable, "-c", head + textwrap.dedent(code), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
    )  # fmt: skip


QUEUE_ONLY = """
import httpx, web_queue as WQ
from pathlib import Path
root, base, who, n = Path(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4])
wire = WQ.RequestsWire()
wire._adapter  # reads the certificates, 0.4 s: inside the first turn it would make its request late
client = httpx.Client(transport=WQ.QueuedTransport(wire, queue=WQ.Queue(root)), trust_env=False)
print([client.get(f"{base}/{who}/{i}").status_code for i in range(n)])
"""


def test_twelve_processes_ask_once_a_second_and_lose_nothing(
    tmp_path: Path, server: tuple[str, list[tuple[float, str]]]
) -> None:
    base, asked = server
    running = [start(QUEUE_ONLY, str(tmp_path), base, f"p{i}", "2") for i in range(12)]
    done = [p.communicate(timeout=80) for p in running]
    assert [out.strip() for out, _ in done] == ["[200, 200]"] * 12, [err[-300:] for _, err in done]
    assert sorted(path for _, path in asked) == sorted(
        f"/p{i}/{n}" for i in range(12) for n in (0, 1)
    )
    at = [t for t, _ in asked]
    # what the server sees is the start of a turn plus the time a request travels: a few ms here, more
    # on a busy machine, which moves single requests and not their rate
    assert at[-1] - at[0] >= 23 * 0.99
    assert min(b - a for a, b in zip(at, at[4:], strict=False)) > 4 * 0.5


def test_two_processes_that_want_one_page_make_one_request(
    tmp_path: Path, server: tuple[str, list[tuple[float, str]]]
) -> None:
    base, asked = server
    code = """
    import web_store as WS
    from pathlib import Path
    print(WS.StoreClient(root=Path(sys.argv[1])).get(sys.argv[2]).text)
    """
    running = [start(code, str(tmp_path), f"{base}/same") for _ in range(3)]
    done = [p.communicate(timeout=60) for p in running]
    assert [out.strip() for out, _ in done] == ["<p>page /same</p>"] * 3, done
    assert len(asked) == 1


def test_a_killed_holder_s_turn_is_free_after_its_lease(tmp_path: Path) -> None:
    code = """
    import time, web_queue as WQ
    from pathlib import Path
    with WQ.Queue(Path(sys.argv[1])).turn("h"):
        print("held", flush=True); time.sleep(60)
    """
    holder = start(code, str(tmp_path))
    assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
    holder.kill()
    holder.wait()
    later = WQ.Queue(tmp_path, clock=lambda: time.time() + WQ.LEASE_SECONDS)
    with later.turn("h", wait_seconds=10):
        pass


def test_the_wire_sends_what_the_client_says_and_maps_a_dead_host(
    server: tuple[str, list[tuple[float, str]]],
) -> None:
    base, _ = server
    with httpx.Client(transport=WQ.RequestsWire()) as client:
        assert client.get(base + "/a%20b").text == "<p>page /a%20b</p>"
        with pytest.raises(httpx.ConnectError):
            client.get("http://127.0.0.1:9/")


def test_a_header_with_a_name_outside_ascii_is_passed_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wikimedia names a picture's file in a header as raw UTF-8, which http.client reads as Latin-1."""
    name = "carro_\u00edbero.jpg".encode()

    class Raw:
        length_remaining, headers = 0, {"Content-Disposition": name.decode("latin-1")}

        def read(self, _amount: int, decode_content: bool) -> bytes:
            return b""

    answer = type("Answer", (), {"status_code": 200, "raw": Raw(), "close": lambda _self: None})()
    wire = WQ.RequestsWire()
    monkeypatch.setattr(wire._adapter, "send", lambda *_args, **_kwargs: answer)
    response = wire.handle_request(httpx.Request("GET", "http://h/"))
    assert dict(response.headers.raw)[b"Content-Disposition"] == name


def test_a_file_over_the_limit_is_not_read(
    server: tuple[str, list[tuple[float, str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, _ = server
    with httpx.Client(transport=WQ.RequestsWire()) as client:
        size = len(client.get(base + "/a").content)
        monkeypatch.setattr(WQ, "MAX_BODY_BYTES", size)
        assert len(client.get(base + "/a").content) == size
        monkeypatch.setattr(WQ, "MAX_BODY_BYTES", size - 1)
        with pytest.raises(WQ.TooLarge, match="take another source"):
            client.get(base + "/a")


def test_a_body_without_a_length_is_limited_while_it_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Endless:
        length_remaining, given, closed = None, 0, False

        def read(self, amount: int, decode_content: bool) -> bytes:
            self.given += amount
            return b"x" * amount

        def close(self) -> None:
            self.closed = True

    raw = Endless()
    monkeypatch.setattr(WQ, "MAX_BODY_BYTES", 2_500_000)
    with pytest.raises(WQ.TooLarge):
        WQ._limited_body(raw, httpx.Request("GET", "http://h/"))
    assert raw.given == 3_000_000 and raw.closed


# ------------------------------------------------------------------------------ the factories
FACTORIES: dict[str, Callable[[], httpx.Client]] = {
    "opus_audit/quotes.http_client": Q.http_client,
    "research_web.client": research_web.client,
    "l5/web.client": L5.client,
    "wc/answers.Client": A.Client,
    "fields/harvest.open_client": FH.open_client,
}


@pytest.fixture
def shared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Web:
    """The shared store at `tmp_path`, and `Web` where the socket would be."""
    web = Web()
    monkeypatch.setattr(WQ, "store_root", lambda: tmp_path)
    monkeypatch.setattr(WQ.RequestsWire, "handle_request", lambda _self, request: web(request))
    return web


class TestTheFactories:
    @pytest.mark.parametrize("name", sorted(FACTORIES))
    def test_each_returns_the_store_client(self, name: str, tmp_path: Path, shared: Web) -> None:
        with FACTORIES[name]() as client:
            assert isinstance(client, WS.StoreClient)
            assert client.get(MUSEUM).text == HTML
        with FACTORIES[name]() as client:
            counts = Q.collect([MUSEUM], tmp_path / "run", client, now=lambda: "now")
        assert counts["fetched"] == 1 and shared.urls == [MUSEUM]
        assert shared.asked[0].headers["User-Agent"] == research_web.USER_AGENT

    def test_all_lanes_share_one_store(self, tmp_path: Path, shared: Web) -> None:
        for factory in FACTORIES.values():
            with factory() as client:
                client.get(ARTICLE)
        assert shared.urls == [ARTICLE]

    def test_the_api_client_waits_in_the_same_queue(self, tmp_path: Path, shared: Web) -> None:
        with Fetcher(tmp_path / "api") as net, FH.open_fetcher(tmp_path) as harvest:
            for one in (net, harvest):
                assert isinstance(one._client._transport, WQ.QueuedTransport)
                assert one._client.headers["User-Agent"] == research_web.USER_AGENT

    def test_the_plan_s_witness_reads_wait_in_the_same_queue(self, shared: Web) -> None:
        """`mechanical/plan.get_json` asks Wikidata, its SPARQL endpoint and en.wikipedia."""
        shared.handler = lambda _: httpx.Response(200, json={"n": 1})
        endpoint = "https://www.wikidata.org/w/api.php"
        assert MP.get_json(endpoint, {"ids": "Q1|Q2"}) == {"n": 1}
        (asked,) = shared.asked
        assert dict(asked.url.params) == {"ids": "Q1|Q2"}
        assert asked.headers["User-Agent"] == research_web.USER_AGENT
        assert WQ.Queue().status()["wikimedia_last_hour"] == 1
        shared.handler = lambda _: httpx.Response(404)
        with pytest.raises(MP.PlanError, match="request failed"):
            MP.get_json(endpoint, {"ids": "Q1"})

    def test_the_evidence_fetches_wait_in_the_same_queue(self, shared: Web) -> None:
        """Phase 3 and Phase 4 (`phase3/fetch_stage.HttpFetcher`): never kept in the store, and a
        stop of the queue is "could not ask", as a dead host is."""
        with F.HttpFetcher(max_bytes=20) as fetcher:
            page = fetcher.get("https://en.wikipedia.org/w/api.php?titles=A")
            assert page.body == HTML.encode()[:20] and page.truncated
            assert WQ.Queue().status()["wikimedia_last_hour"] == 1
            shared.handler = lambda _: httpx.Response(429, headers={"Retry-After": "7200"})
            with pytest.raises(F.TransportFailure, match="THROTTLED"):
                fetcher.get("https://en.wikipedia.org/w/api.php?titles=B")

    def test_a_loop_over_kept_pages_does_not_pause(self, tmp_path: Path, shared: Web) -> None:
        with Q.http_client() as client:
            client.get(MUSEUM)
            Q.collect(
                [MUSEUM, MUSEUM + "?again"], tmp_path / "run", client, now=lambda: "now",
                sleep=lambda _: pytest.fail("the queue paces, not the loop"),
            )  # fmt: skip

    def test_the_quote_check_reads_the_store(
        self, tmp_path: Path, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        for _ in range(2):
            assert quote_check.main(["--url", MUSEUM, "--quote", "raised in 2500 BC by its"]) == 0
        assert shared.urls == [MUSEUM] and '"outcome": "found"' in capsys.readouterr().out

    def test_the_quote_check_calls_a_throttle_no_finding(
        self, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        shared.handler = lambda _: httpx.Response(429, headers={"Retry-After": "7200"})
        assert quote_check.main(["--url", ARTICLE, "--quote", "raised in 2500 BC"]) == 2
        captured = capsys.readouterr()
        assert "THROTTLED" in captured.err and not captured.out

    def test_no_mailbox_and_one_user_agent_in_scripts_remediation(self) -> None:
        mailbox = re.compile(r"[\w.+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}")
        for path in REMEDIATION.rglob("*.py"):
            assert not mailbox.search(path.read_text(encoding="utf-8")), path
        assert research_web.USER_AGENT == (
            "AncientMapRemediation/1.0 (research; https://ancientnerds.com)"
        )
        assert FH.USER_AGENT == A.USER_AGENT == L5.USER_AGENT == Q.USER_AGENT
        assert Q.USER_AGENT == research_web.USER_AGENT


# ------------------------------------------------------------------------------ the commands
def wiki_cache(root: Path) -> Path:
    """The shared Wikipedia cache as `tools/wiki_cache.py` lays it out: one article under its own
    title, one under a redirect's."""
    lines = []
    for title, resolved in (("Stonehenge", "Stonehenge"), ("Old Sarum Hill", "Old Sarum")):
        name = f"{hashlib.sha1(title.encode()).hexdigest()}.json"
        (root / "en").mkdir(parents=True, exist_ok=True)
        page = {"lang": "en", "title": title, "resolved_title": resolved, "pageid": 1, "revid": 77,
                "timestamp": "2026-12-20T00:00:00Z", "fetched_at": "2026-12-21T22:00:00+00:00",
                "text": f"{resolved} is a monument.\n\n\nIt was raised in 2500 BC."}  # fmt: skip
        (root / "en" / name).write_text(json.dumps(page), encoding="utf-8")
        lines.append({"site_id": "s", "lang": "en", "title": title, "file": f"en\\{name}"})
    (root / "INDEX.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    return root


class TestRead:
    def test_an_article_of_the_wikipedia_cache_costs_no_request(
        self, tmp_path: Path, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cache = wiki_cache(tmp_path / "wiki")
        for title in ("Stonehenge", "Old_Sarum"):
            url = f"https://en.wikipedia.org/wiki/{title}"
            assert WS.main(["read", "--url", url, "--wiki-cache", str(cache)]) == 0
            out = capsys.readouterr().out
            assert "SOURCE: wiki cache, revision 77 of 2026-12-20" in out
            assert out.endswith("is a monument. It was raised in 2500 BC.\n")
        assert shared.urls == []
        assert WS.main(["read", "--url", ARTICLE, "--wiki-cache", str(cache), "--page"]) == 0
        assert "SOURCE: fetched now" in capsys.readouterr().out and shared.urls == [ARTICLE]

    def test_the_cache_s_titles_are_read_from_it_once_per_state(
        self, tmp_path: Path, shared: Web, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every page of the cache is opened for them, so a redirect asks for them once."""
        cache = wiki_cache(tmp_path / "wiki")
        load, loads = WS.IW.WikiIndex.load, []
        monkeypatch.setattr(
            WS.IW.WikiIndex, "load", lambda root: (loads.append(root), load(root))[1]
        )
        url = "https://en.wikipedia.org/wiki/Old_Sarum"
        store = WS.Store(tmp_path / "store")
        texts = {WS.cached_article(url, cache, store).text for _ in range(3)}
        assert len(texts) == 1 and len(loads) == 1
        assert not list(store.root.rglob("*.tmp"))
        index = cache / WS.IW.INDEX_FILE
        index.write_text(index.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        assert WS.cached_article(url, cache, store) is not None and len(loads) == 2

    def test_words_the_cached_text_lacks_are_not_called_missing_from_the_page(
        self, tmp_path: Path, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cache = wiki_cache(tmp_path / "wiki")
        find = ["read", "--url", ARTICLE, "--wiki-cache", str(cache), "--find", "Built by"]
        assert WS.main(find) == 0
        out = capsys.readouterr().out
        assert "NOT IN THE CACHED TEXT" in out and "--page" in out and "NOT ON THIS PAGE" not in out
        assert WS.main([*find, "--page"]) == 0
        assert "NOT ON THIS PAGE: Built by" in capsys.readouterr().out

    def test_a_batch_reads_every_line_s_page_in_their_order(
        self, shared: Web, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A page that is not read says so in its place, stops no other, and is the exit code."""
        lines = [
            f"--url {MUSEUM} --find 'the ring  was' \"nowhere's\"",
            "",
            f"--url {GONE}",
            "--url http://127.0.0.1/x",
            f"--url {MUSEUM} --max 5",
        ]
        shared.handler = lambda r: httpx.Response(404 if str(r.url) == GONE else 200, html=HTML)
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO("\n".join(lines).encode())))
        assert WS.main(["batch"]) == WS.EXIT_REFUSED
        captured = capsys.readouterr()
        parts = re.split(r"^===== ", captured.out, flags=re.MULTILINE)[1:]
        assert [part.splitlines()[0] for part in parts] == [
            f"1 of 4: {MUSEUM}", f"2 of 4: {GONE}", "3 of 4: http://127.0.0.1/x", f"4 of 4: {MUSEUM}",
        ]  # fmt: skip
        assert "NOT ON THIS PAGE: nowhere's" in parts[0] and "[at " in parts[0]
        assert "NOT READ: read: HTTP 404" in parts[1]
        assert "REFUSED: " in parts[2]
        assert "[CUT at 5 of" in parts[3]
        assert sorted(shared.urls) == sorted([MUSEUM, GONE]) and not captured.err

    @pytest.mark.parametrize("line", ["https://a.org/x", "--url 'https://a.org/x", "--find x"])
    def test_a_line_that_is_no_read_stops_the_batch_before_a_request(
        self,
        shared: Web,
        line: str,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        stdin = io.TextIOWrapper(io.BytesIO(f"--url {MUSEUM}\n{line}\n".encode()))
        monkeypatch.setattr("sys.stdin", stdin)
        assert WS.main(["batch"]) == WS.EXIT_NOT_READ
        assert f"line 2 is no list of `read`'s options: {line}" in capsys.readouterr().err
        assert shared.urls == []

    def test_an_article_the_cache_lacks_is_read_live_once(
        self, tmp_path: Path, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        cache = wiki_cache(tmp_path / "wiki")
        url = "https://en.wikipedia.org/wiki/Avebury"
        for origin in ("fetched now", "web store, fetched 20"):
            assert WS.main(["read", "--url", url, "--wiki-cache", str(cache)]) == 0
            assert f"SOURCE: {origin}" in capsys.readouterr().out
        assert shared.urls == [url]

    def test_a_host_that_always_refuses_is_not_asked_again(
        self, shared: Web, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(WQ, "INTERVAL_SECONDS", 0.0)
        shared.handler = lambda _: httpx.Response(403)
        last = WQ.REFUSING_AFTER
        for number in range(last + 2):
            assert WS.main(["read", "--url", f"{MUSEUM}/{number}"]) == WS.EXIT_NOT_READ
        assert len(shared.urls) == last
        assert "refused each of the last 8 requests" in capsys.readouterr().err.splitlines()[-1]
        assert WS.main(["read", "--url", "https://other.example.org/a"]) == WS.EXIT_NOT_READ
        assert len(shared.urls) == last + 1

    def test_one_answer_among_the_refusals_keeps_a_host_in_reach(self, tmp_path: Path) -> None:
        clock = Clock()
        queue = WQ.Queue(tmp_path, clock=clock.time, sleep=clock.sleep)
        for status in (200, *[403] * 7):
            queue.log("h", "h", "https://h/a", status, None)
            clock.sleep(1.0)
        assert queue.refuses("h") is None
        queue.log("h", "h", "https://h/a", None, "ConnectError")
        assert "(HTTP 403, no answer)" in (queue.refuses("h") or "")
        clock.sleep(WQ.REFUSING_SECONDS)
        assert queue.refuses("h") is None

    def test_a_process_reads_a_pdf_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Its text takes a program of its own, and an agent asks it for one passage after another."""
        read: list[bytes] = []
        monkeypatch.setattr(WS, "_TEXTS", {})
        monkeypatch.setattr(WS, "KEPT_TEXTS", 2)
        monkeypatch.setattr(WS.Q, "page_source", lambda _, body: (read.append(body), body)[1])
        for body in (b"1", b"1", b"2", b"3", b"3", b"1"):
            assert WS.page_text("application/pdf", body) == body
        assert read == [b"1", b"2", b"3", b"1"] and len(WS._TEXTS) == 2

    def test_find_prints_only_the_passages_and_names_what_is_missing(
        self, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        text = "x" * 5000 + " The RING was raised. " + "y" * 5000 + " a ring ditch " + "z" * 5000
        shared.handler = lambda _: httpx.Response(200, html=f"<p>{text}</p>")
        assert WS.main(["read", "--url", MUSEUM, "--find", "the ring  was", "ring ditch",
                        "no such words", "--around", "60"]) == 0  # fmt: skip
        out = capsys.readouterr().out
        assert "The RING was raised." in out and "a ring ditch" in out and len(out) < 500
        assert "NOT ON THIS PAGE: no such words" in out and "LENGTH: 15" in out

    def test_two_find_options_are_both_looked_for(
        self, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert WS.main(["read", "--url", MUSEUM, "--find", "the ring", "--find", "by its", "gone",
                        "--around", "1"]) == 0  # fmt: skip
        out = capsys.readouterr().out
        assert "] The ring" in out and "] by its" in out and "NOT ON THIS PAGE: gone" in out

    def test_a_json_page_is_read_as_the_quote_check_reads_it(
        self, shared: Web, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Wikidata serves its letters as `\\u` escapes: the words are in the decoded strings, a
        number only in the JSON as served."""
        body = {"it": {"value": "reperti della citt\u00e0 di Napoli storica"}, "latitude": 40.85}
        served = json.dumps(body).encode()
        assert b"\\u00e0" in served
        shared.handler = lambda _: httpx.Response(
            200, headers={"Content-Type": "application/json"}, content=served
        )
        words = "reperti della citt\u00e0 di Napoli storica"
        find = ["read", "--url", MUSEUM, "--find"]
        assert WS.main([*find, words, '"latitude": 40.85', "value reperti"]) == 0
        out = capsys.readouterr().out
        assert words in out and '"latitude": 40.85' in out
        assert out.endswith("NOT ON THIS PAGE: value reperti\n")  # two strings, no quote
        with WS.StoreClient() as client:
            for quote, found in (
                (words, True),
                ('"latitude": 40.85', True),
                ("value reperti", False),
            ):
                assert quote_check.self_check(MUSEUM, quote, client, tmp_path / "p")["ok"] is found
        assert WS.main(["read", "--url", MUSEUM]) == 0
        out = capsys.readouterr().out
        assert words in out and "\\u00e0" not in out and "JSON" in out

    def test_a_cut_text_says_so(self, shared: Web, capsys: pytest.CaptureFixture[str]) -> None:
        assert WS.main(["read", "--url", MUSEUM, "--max", "10"]) == 0
        assert "[CUT at 10 of 47 characters" in capsys.readouterr().out
        assert WS.main(["read", "--url", MUSEUM, "--find", "e", "--around", "1", "--max", "2"]) == 0
        assert "more passage(s) not shown" in capsys.readouterr().out

    def test_what_is_printed_is_what_the_quote_check_finds(
        self, shared: Web, tmp_path: Path
    ) -> None:
        with WS.StoreClient() as client:
            reading = WS.read(MUSEUM, client)
            assert reading.text == "The ring was raised in 2500 BC by its builders."
            assert quote_check.self_check(MUSEUM, reading.text, client, tmp_path / "p")["ok"]

    @pytest.mark.parametrize(
        "url",
        ["https://ancientnerds.com/sites/x", "https://www.wikiwand.com/en/A", "ftp://a.org/x"],
    )
    def test_what_is_no_source_is_not_read(
        self, url: str, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert WS.main(["read", "--url", url]) == WS.EXIT_REFUSED
        assert "REFUSED" in capsys.readouterr().err and not shared.asked

    def test_a_refusal_and_a_throttle_are_told_apart(
        self, shared: Web, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        shared.handler = lambda _: httpx.Response(403)
        assert WS.main(["read", "--url", MUSEUM]) == WS.EXIT_NOT_READ
        assert "HTTP 403" in capsys.readouterr().err
        shared.handler = lambda _: httpx.Response(429, headers={"Retry-After": "7200"})
        assert WS.main(["read", "--url", ARTICLE, "--page"]) == WS.EXIT_THROTTLED
        assert "THROTTLED" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "title",
        [
            "Making sure you&#39;re not a bot!",
            "Checking your browser - reCAPTCHA",
            "Just a moment...",
        ],
    )
    def test_a_bot_check_is_not_the_page(
        self, title: str, shared: Web, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        """Pleiades answers it with HTTP 200: it was kept, and every reader got it for the page."""
        shared.handler = lambda _: httpx.Response(
            200, html=f'<html><head><title id="t"> {title}</title></head><p>Loading...</p></html>'
        )
        place = "https://pleiades.stoa.org/places/423025"
        assert WS.main(["read", "--url", place]) == WS.EXIT_NOT_READ
        said = capsys.readouterr().err
        assert "a bot check, not the page" in said and "places/<id>/json" in said
        with WS.StoreClient() as client:
            seen = quote_check.self_check(place, "Loading...", client, tmp_path / "p")
        assert not seen["ok"] and len(shared.asked) == 2  # asked again: it was not kept
        shared.handler = lambda _: httpx.Response(200, html="<title>Browser games</title><p>a</p>")
        assert WS.main(["read", "--url", place]) == 0

    def test_prefetch_is_resumable_and_names_its_failures(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sites = [
            {"id": "a", "enwiki": "Stonehenge", "source_url": ARTICLE},
            {"id": "b", "enwiki": None, "source_url": "https://de.wikipedia.org/wiki/Heuneburg"},
            {"id": "c", "enwiki": "Gone", "source_url": "https://museum.example.org/c"},
        ]
        titles = tmp_path / "titles.out"
        titles.write_text("SET\n indexes [x]\n" + json.dumps(sites, indent=1), encoding="utf-8")
        assert WS.site_articles(titles) == [
            "https://de.wikipedia.org/wiki/Heuneburg",
            "https://en.wikipedia.org/wiki/Gone",
            ARTICLE,
        ]
        web = Web(lambda r: httpx.Response(404 if r.url.path.endswith("Gone") else 200, html=HTML))
        with client_on(tmp_path / "s", web, Clock()) as client:
            first = WS.prefetch(WS.site_articles(titles), client)
            again = WS.prefetch(WS.site_articles(titles), client)
        assert first["fetched"] == 2 and again["kept_before"] == 2 and again["fetched"] == 0
        assert [f["why"] for f in again["failed"]] == ["HTTP 404"] and len(web.asked) == 4

    def test_status_counts_the_hour_per_host(
        self, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        WS.main(["read", "--url", MUSEUM])
        capsys.readouterr()
        assert WS.main(["status"]) == 0
        status = json.loads(capsys.readouterr().out)
        assert status["requests_last_hour"] == {"museum.example.org": 1}
        assert status["waiting"] == 0 and status["refusals_last_day"] == 0


# ------------------------------------------------------------------------------ the rules
class TestTheRules:
    def test_the_politeness_sends_every_agent_through_the_store(self) -> None:
        for role in WR.VERIFIER_ROLES | WR.RESEARCHER_ROLES:
            rule = WR.rule_for_role(role)
            assert "web_store.py read --url" in rule and "curl -A" not in rule
            assert "An HTTP 403 or 429 is a throttle and NEVER a finding" in rule

    def test_every_brief_that_sends_an_agent_to_the_web_names_the_command(self) -> None:
        """The lanes whose exported prompt does not carry the politeness say it in the brief."""
        for name, parts in HO.BRIEF_PARTS.items():
            assert WR.POLITENESS in parts["evidence"], name
        for module in (L5H, SR, AJ):
            assert "{politeness}" in module.BRIEF and "own web research" in module.BRIEF

    def test_the_width_is_one_number(self) -> None:
        from teaser import run as TR

        assert WR.MAX_PARALLEL_WEB == 12 and not hasattr(TR, "MAX_PARALLEL_WEB")

    def test_a_question_asked_before_the_store_is_rebuilt_as_it_was_asked(self) -> None:
        now = f"QUESTION\n{WR.VERIFIER_RULE}\nend"
        before = f"QUESTION\n{WR.VERIFIER_RULE_CURL}\nend"
        assert before != now and "curl -A 'AncientMapRemediation/1.0" in before

        def sha(text: str) -> str:
            return hashlib.sha256(text.encode("utf-8")).hexdigest()

        assert WR.as_asked(now, sha(before)) == before
        assert WR.as_asked(now, sha(now)) == now
        assert WR.as_asked(now, sha("another question")) == now  # the caller's comparison refuses

    def test_the_wording_of_the_earlier_questions_is_frozen(self) -> None:
        assert hashlib.sha256(WR.POLITENESS_CURL.encode()).hexdigest() == PINNED_CURL


#: sha256 of `POLITENESS` as the commit before the page store (cb38841) carries it.
PINNED_CURL = "9aac7ce2adf0869c0f29ce8a7eef9e3f352b35bf78063b8adb912a97b2b426f4"


class TestThePageServer:
    """`web_server.py` answers what `web_store.py` prints, for the light half of the command."""

    @pytest.fixture
    def server(
        self, tmp_path: Path, shared: Web, monkeypatch: pytest.MonkeyPatch
    ) -> Iterator[WV.Server]:
        shared.handler = lambda r: httpx.Response(404 if str(r.url) == GONE else 200, html=HTML)
        path = tmp_path / WV.SERVER_FILE
        monkeypatch.setattr(WC, "SERVER_FILE", path)
        with WS.StoreClient() as client, WV.Server(client) as server:
            thread = threading.Thread(target=WV.serve, args=(server, path))
            thread.start()
            while not path.is_file():
                time.sleep(0.01)
            yield server
            server.shutdown()
            thread.join()

    def test_the_file_is_where_the_store_is(self) -> None:
        assert WC.SERVER_FILE.name == WV.SERVER_FILE
        assert WC.SERVER_FILE.parent.parts[-4:] == WQ.STORE_SUBDIR.parts

    @pytest.mark.parametrize(
        "argv",
        [
            ["read", "--url", MUSEUM, "--find", "the ring  was", "na\u00efve"],
            ["read", "--url", GONE],
            ["read", "--url", "http://127.0.0.1/x"],
        ],
        ids=["found", "gone", "refused"],
    )
    def test_a_call_gets_the_same_output_and_exit_code(
        self, server: WV.Server, shared: Web, argv: list[str], capsys: pytest.CaptureFixture[str]
    ) -> None:
        code = WC.ask(argv)
        served = capsys.readouterr()
        assert WS.main(argv) == code
        alone = capsys.readouterr()
        fetched = re.compile(r"fetched now|web store, fetched \S+")
        assert fetched.sub("", served.out) == fetched.sub("", alone.out) and served.err == alone.err
        assert ("NOT ON THIS PAGE: na\u00efve" if argv[2] == MUSEUM else "") in served.out
        assert (code == 0) == bool(served.out) == (not served.err)

    def test_the_answer_goes_to_the_streams_of_the_call(
        self,
        server: WV.Server,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """A server in the same process redirects the two streams while it reads the command."""
        connect = socket.create_connection

        class Link:
            def __init__(self, *args: Any) -> None:
                self.link = connect(*args)

            def __getattr__(self, name: str) -> Any:
                return getattr(self.link, name)

            def __enter__(self) -> Link:
                return self

            def __exit__(self, *_: Any) -> None:
                self.link.close()

            def sendall(self, data: bytes) -> None:
                monkeypatch.setattr("sys.stdout", io.StringIO())
                monkeypatch.setattr("sys.stderr", io.StringIO())
                self.link.sendall(data)

        with monkeypatch.context() as patched:
            patched.setattr(WC.socket, "create_connection", Link)
            assert WC.ask(["read", "--url", GONE]) == WS.EXIT_NOT_READ
        assert "404" in capsys.readouterr().err

    def test_a_batch_comes_part_by_part(
        self,
        server: WV.Server,
        capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        lines = f"--url {MUSEUM} --find 'the ring  was'\n--url {GONE}\n"
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(lines.encode())))
        assert WC.ask(["batch"]) == WS.EXIT_NOT_READ
        out = capsys.readouterr().out
        assert out.index(f"===== 1 of 2: {MUSEUM}") < out.index(f"===== 2 of 2: {GONE}")
        assert "[at " in out and "NOT READ: read: HTTP 404" in out

    def test_wrong_options_are_told_as_without_a_server(
        self, server: WV.Server, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert WC.ask(["read", "--uri", MUSEUM]) == 2
        assert "--url" in capsys.readouterr().err and shared.urls == []

    def test_a_caller_without_the_token_gets_nothing(
        self, server: WV.Server, shared: Web, capsys: pytest.CaptureFixture[str]
    ) -> None:
        kept = json.loads(WC.SERVER_FILE.read_text(encoding="utf-8"))
        WC.SERVER_FILE.write_text(json.dumps({**kept, "token": "x"}), encoding="utf-8")
        assert WC.ask(["read", "--url", MUSEUM]) == 1
        assert "run this again" in capsys.readouterr().err and shared.urls == []

    @pytest.mark.parametrize("replaced", [False, True])
    def test_a_server_that_ends_takes_only_its_own_address_with_it(
        self, tmp_path: Path, replaced: bool
    ) -> None:
        path = tmp_path / WV.SERVER_FILE
        newer = {"port": 1, "token": "newer", "pid": 1}
        with WS.StoreClient(root=tmp_path) as client, WV.Server(client) as old:
            thread = threading.Thread(target=WV.serve, args=(old, path))
            thread.start()
            while not path.is_file():
                time.sleep(0.01)
            if replaced:
                path.write_text(json.dumps(newer), encoding="utf-8")
            old.shutdown()
            thread.join()
        assert path.exists() == replaced

    def test_calls_at_once_are_answered_at_once(self, server: WV.Server, shared: Web) -> None:
        """A page that takes long does not keep the others waiting."""
        slow, asked = threading.Event(), threading.Event()

        def web(request: httpx.Request) -> httpx.Response:
            if "slow" in str(request.url):
                asked.set()
                slow.wait(30)
            return httpx.Response(200, html=HTML)

        shared.handler = web
        codes: list[int | None] = []
        waiting = threading.Thread(
            target=lambda: codes.append(WC.ask(["read", "--url", "https://slow.example.org/a"]))
        )
        waiting.start()
        assert asked.wait(30)
        assert WC.ask(["read", "--url", MUSEUM]) == 0 and codes == []
        slow.set()
        waiting.join(30)
        assert codes == [0]

    @pytest.mark.parametrize(
        "argv", [["status"], ["read", "--url", MUSEUM, "--wiki-cache", "x"], []]
    )
    def test_what_is_not_for_a_server_is_done_by_the_command(
        self, server: WV.Server, argv: list[str]
    ) -> None:
        assert WC.ask(argv) is None

    def test_without_a_server_the_command_does_it_itself(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(WC, "SERVER_FILE", tmp_path / "none.json")
        assert WC.ask(["read", "--url", MUSEUM]) is None
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        killed = tmp_path / "killed.json"
        killed.write_text(json.dumps({"port": port, "token": "t", "pid": 0}), encoding="utf-8")
        monkeypatch.setattr(WC, "SERVER_FILE", killed)
        assert WC.ask(["read", "--url", MUSEUM]) is None
