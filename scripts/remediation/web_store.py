"""The one page store of the remediation: every page is fetched once, for all lanes and worktrees.

    ./.venv/Scripts/python.exe scripts/remediation/web_store.py read --url URL [--find "words" ...]
    ./.venv/Scripts/python.exe scripts/remediation/web_store.py batch < one line of `read`'s options per page
    ./.venv/Scripts/python.exe scripts/remediation/web_store.py refresh --url URL
    ./.venv/Scripts/python.exe scripts/remediation/web_store.py prefetch --sites titles.out
    ./.venv/Scripts/python.exe scripts/remediation/web_store.py status
    ./.venv/Scripts/python.exe scripts/remediation/web_store.py slim

`read` is how an agent reads a page: it prints the page's text as the quote check reads it
(`opus_audit/quotes.page_source`), or only the passages around the words asked for, so a quote copied
from it is found at import. An English Wikipedia article the shared cache holds is answered from there
without a request (its plain text: no table, no infobox - `--page` reads the page itself). `batch` reads
several pages in one process, `BATCH_AT_ONCE` at a time: most of a `read`'s work is starting Python.
While `web_server.py` runs, it answers both commands (`web_client.py`), with the same output. A host
that refused every one of its last requests is not asked again for a while (`web_queue.Queue.refuses`).

`StoreClient` is the `httpx.Client` the lanes' client factories return (`opus_audit/quotes.http_client`,
`research_web.client`, `l5/web.client`, `wc/answers.Client`, `fields/harvest.open_client`), so every
quote check, `check-answer` and import reads the same store and waits in the same queue
(`web_queue.py`) without a change in the lane. `get(url)` with nothing else is a page: it is answered
from the store, or fetched once and kept. Any other call (a query with `params`, a POST) is no page:
it takes its turn in the queue and is never kept.

**What is kept:** a 200 answer the quote check can read (`quotes.page_kind`: HTML, JSON, a PDF, any
other `text/*`). A refusal, a bot check (`quotes.is_bot_check`: some hosts answer it with HTTP 200), an
error, a throttle and a transport failure never are, so asking again asks the web again; a picture, an
archive or another download is not either (the image lanes keep their own files, and what no quote can
be checked on would only fill the disk).

**Layout** (`output/remediation/cache/web_store/` of the main checkout):

    pages/<2>/<38 hex>/<UTC time>.json      the fetch: url, status, final_url, hops, content_type,
                                            bytes, body_sha256, fetched_at
    pages/<2>/<38 hex>/<UTC time>.body.gz   its body, or
    pages/<2>/<38 hex>/<UTC time>.text.gz   a large PDF's text (`text_of`), its record then has `text_sha256`
    wiki_titles/<index state>.json          the titles of the shared Wikipedia cache, by file
    queue.sqlite3                           the queue's state and the request log

**A PDF of `TEXT_ONLY_BYTES` or more is kept as its text**, the text `quotes.pdftotext` gives the quote check
and nothing else of it: 132 such files took 2.6 of the store's 3.5 GB on 2026-12-22, and every import copied
them once more. It is served as `text/plain`, and its record still names the PDF's type, size and sha256.
`slim` does the same to the versions kept before.

A version is written once and never changed (`slim` apart); the newest is served and `refresh` adds one, so what an
earlier answer quoted stays. A file a crash damaged raises `StoreError`, which names it and that way
out. Two processes that ask for one URL at once make one request: the page's
own turn is held over the fetch, and the second one finds the first one's version.
"""

# ruff: noqa: E402
from __future__ import annotations

import sys

if __name__ == "__main__":  # a running page server answers before the imports below are paid for
    import web_client

    if (_answered := web_client.ask(sys.argv[1:])) is not None:
        raise SystemExit(_answered)

import argparse
import gzip
import hashlib
import json
import os
import re
import shlex
import subprocess
import threading
import zlib
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag

import httpx

_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[2]
for _path in (ROOT, ROOT / "scripts" / "remediation"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import research_web  # noqa: E402
import run_files as RF  # noqa: E402
import web_queue as WQ  # noqa: E402
from identity import wiki as IW  # noqa: E402 - the shared Wikipedia cache and its URLs
from opus_audit import quotes as Q  # noqa: E402

PAGES = "pages"
TITLES = "wiki_titles"
AROUND_CHARS = 600
MAX_CHARS = 6000
#: The pages `batch` reads at a time: the queue paces the requests, this bounds the waiting threads.
BATCH_AT_ONCE = 6
#: The page texts a process keeps in memory (`page_text`).
KEPT_TEXTS = 150
#: From this size on a PDF is kept as its text.
TEXT_ONLY_BYTES = 1_000_000
TEXT_TYPE = "text/plain; charset=utf-8"

#: Pleiades answers its HTML pages with a bot check since December 2026 and serves each place's data
#: at an address of its own.
PLEIADES = "read and quote the place's own data, https://pleiades.stoa.org/places/<id>/json"

EXIT_NOT_READ = 1
EXIT_REFUSED = 2
EXIT_THROTTLED = 3


class StoreError(RuntimeError):
    """The store does not hold what a record of it names, or an input is not what it should be."""


# ------------------------------------------------------------------------------ the store
def page_url(url: str) -> str:
    """The one spelling of a page's address: `&amp;` read as `&`, no fragment, a Wikipedia article
    spelled as the lanes spell it."""
    plain = urldefrag(Q.canonical_url(url)[0]).url
    article = IW.url_page(plain)
    return plain if article is None else IW.article_url(*article)


@dataclass(frozen=True)
class Page:
    """One kept fetch: its record and what is kept of the page: its body, or a large PDF's text."""

    record: dict[str, Any]
    body: bytes

    def response(self) -> httpx.Response:
        """The answer as the client gave it, the redirect hops included, and when it was fetched."""
        hops = [
            httpx.Response(302, request=httpx.Request("GET", hop)) for hop in self.record["hops"]
        ]
        return httpx.Response(
            200,
            headers={
                "Content-Type": TEXT_TYPE
                if "text_sha256" in self.record
                else self.record["content_type"]
            },
            content=self.body,
            request=httpx.Request("GET", self.record["final_url"]),
            history=hops,
            extensions={Q.FETCHED_AT: self.record["fetched_at"]},
        )


def text_of(content_type: str, body: bytes) -> bytes | None:
    """The text a large PDF is kept as, or None for a page whose body is kept: a small or another one,
    and a PDF the quote check cannot read, so that it says so again."""
    if len(body) < TEXT_ONLY_BYTES or Q.page_kind(content_type, body) != "pdf":
        return None
    try:
        return Q.pdftotext(body).encode("utf-8")
    except (Q.PdfUnreadable, subprocess.TimeoutExpired):
        return None


class Store:
    """The kept pages under one root (`web_queue.store_root`, asked for at the first use)."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root

    @property
    def root(self) -> Path:
        if self._root is None:
            self._root = WQ.store_root()
        return self._root

    def directory(self, url: str) -> Path:
        key = Q.url_key(page_url(url))
        return self.root / PAGES / key[:2] / key[2:40]

    def load(self, url: str) -> Page | None:
        """The newest kept version of a page, or None. One that cannot be read, or whose body is not
        its record's, raises: an older version is not what the page says now."""
        versions = sorted(self.directory(url).glob("*.json"))
        if not versions:
            return None
        path = versions[-1]
        way_out = f"fetch it again: web_store.py refresh --url '{page_url(url)}'"
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            text = "text_sha256" in record
            kept = path.with_suffix(".text.gz" if text else ".body.gz")
            body = gzip.decompress(kept.read_bytes())
        except (OSError, EOFError, zlib.error, ValueError) as exc:  # a cut or zeroed file
            raise StoreError(f"{path} or its body is damaged ({exc!r}); {way_out}") from exc
        if hashlib.sha256(body).hexdigest() != record["text_sha256" if text else "body_sha256"]:
            raise StoreError(f"{kept} is not the body its record names; {way_out}")
        return Page(record, body)

    def save(self, url: str, response: httpx.Response) -> Page:
        """Keep a fetched page as its newest version: the body or the text, then the record that
        names it."""
        body, content_type = response.content, response.headers.get("Content-Type", "")
        text = text_of(content_type, body)
        fetched = datetime.now(UTC)
        directory = self.directory(url)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{fetched:%Y%m%dT%H%M%S%f}Z.json"
        record = {
            "url": page_url(url),
            "status": response.status_code,
            "final_url": str(response.url),
            "hops": [str(hop.url) for hop in response.history],
            "content_type": content_type,
            "bytes": len(body),
            "body_sha256": hashlib.sha256(body).hexdigest(),
            "fetched_at": fetched.isoformat(timespec="seconds"),
        }
        if text is None:
            path.with_suffix(".body.gz").write_bytes(gzip.compress(body, mtime=0))
            _write_record(path, record)
            return Page(record, body)
        return _keep_text(path, record, text)


def _write_record(path: Path, record: dict[str, Any]) -> None:
    """A record appears whole or not at all, also over an older one."""
    partial = path.with_suffix(".tmp")
    RF.write_json(partial, record)
    partial.replace(path)


def _keep_text(path: Path, record: dict[str, Any], text: bytes) -> Page:
    record = {**record, "text_sha256": hashlib.sha256(text).hexdigest()}
    path.with_suffix(".text.gz").write_bytes(gzip.compress(text, mtime=0))
    _write_record(path, record)
    return Page(record, text)


def slim(root: Path) -> dict[str, int]:
    """Keep the large PDFs of the store as their text. A body goes only after its record names the
    text, and all of them at the end, so a reader that has just read the old record finds its body."""
    done: list[Path] = []
    unreadable = 0
    for kept in sorted((root / PAGES).glob("*/*/*.body.gz")):
        path = kept.with_name(kept.name.removesuffix(".body.gz") + ".json")
        if kept.stat().st_size < TEXT_ONLY_BYTES // 10 or not path.exists():
            continue  # no PDF of that size packs ten times smaller: the many small pages stay unread
        record = json.loads(path.read_text(encoding="utf-8"))
        if "text_sha256" in record:  # an earlier `slim` that did not reach its end
            done.append(kept)
            continue
        body = gzip.decompress(kept.read_bytes())
        if hashlib.sha256(body).hexdigest() != record["body_sha256"]:
            raise StoreError(f"{kept} is not the body its record names")
        text = text_of(record["content_type"], body)
        if text is None:
            unreadable += Q.page_kind(record["content_type"], body) == "pdf"
            continue
        _keep_text(path, record, text)
        done.append(kept)
    freed = sum(kept.stat().st_size for kept in done)
    for kept in done:
        kept.unlink()
    return {"kept_as_text": len(done), "freed_bytes": freed, "pdf_kept_whole": unreadable}


def is_page(response: httpx.Response) -> bool:
    """Whether an answer is a page to keep (module docstring). MediaWiki reports an API error with
    HTTP 200 and names it in a header."""
    return (
        response.status_code == 200
        and bool(response.content)
        and "Retry-After" not in response.headers
        and "MediaWiki-API-Error" not in response.headers
        and Q.page_kind(response.headers.get("Content-Type", ""), response.content) != ""
        and not Q.is_bot_check(response.content)
    )


class StoreClient(httpx.Client):
    """The lanes' client: pages from the store, everything through the machine's queue."""

    #: The queue spaces the requests, so a loop over pages needs no pause (`quotes.collect`).
    paced = True

    def __init__(
        self,
        user_agent: str = research_web.USER_AGENT,
        *,
        root: Path | None = None,
        wire: httpx.BaseTransport | None = None,
        wait_seconds: float = WQ.WAIT_SECONDS,
    ) -> None:
        self.store = Store(root)
        self.queue = WQ.Queue(root)
        self._page_wait = 2 * wait_seconds  # another process may be waiting for this very page
        super().__init__(
            headers={"User-Agent": user_agent},
            follow_redirects=True,
            timeout=research_web.TIMEOUT_SECONDS,
            transport=WQ.QueuedTransport(wire, self.queue, wait_seconds=wait_seconds),
            trust_env=False,
        )

    def get(self, url: Any, **kwargs: Any) -> httpx.Response:
        if kwargs or not isinstance(url, str):
            return super().get(url, **kwargs)
        kept = self.store.load(url)
        return self._fetch(url, refresh=False) if kept is None else kept.response()

    def request(self, method: str, url: Any, **kwargs: Any) -> httpx.Response:
        """httpx's own request, with its one family of errors: a URL it cannot parse (a bad port, a
        host IDNA refuses) is that page's failed fetch and not the end of a whole import."""
        try:
            return super().request(method, url, **kwargs)
        except (httpx.InvalidURL, UnicodeError) as exc:
            raise httpx.UnsupportedProtocol(f"{url!r} is no URL to ask: {exc}") from exc

    def refresh(self, url: str) -> httpx.Response:
        """Fetch a page again and keep it as the newest version."""
        return self._fetch(url, refresh=True)

    def _fetch(self, url: str, *, refresh: bool) -> httpx.Response:
        name = f"page {Q.url_key(page_url(url))}"
        try:
            with self.queue.turn(name, interval=0.0, wait_seconds=self._page_wait):
                kept = None if refresh else self.store.load(url)
                if kept is not None:
                    return kept.response()
                response = super().get(url)
                return self.store.save(url, response).response() if is_page(response) else response
        except WQ.NoTurn as exc:
            why = f"THROTTLED, another process is still fetching {url}: {exc}. Run this again."
            if WQ.queue_of(httpx.URL(url).host) == WQ.WIKIMEDIA:
                raise WQ.WikimediaThrottled(why) from exc
            raise WQ.HostThrottled(why) from exc


# ------------------------------------------------------------------------------ reading
@dataclass(frozen=True)
class Reading:
    """A page's text and where it came from."""

    origin: str
    text: str
    #: The page's text without its tables and infobox: what is missing here may stand on the page.
    partial: bool = False
    #: The JSON as served, where `text` is its decoded strings: a number stands only here.
    served: str = ""


class NotRead(RuntimeError):
    """The page has no text here: the server's answer, or what the body is."""


@cache
def shared_wiki_cache() -> Path:
    """The main checkout's Wikipedia cache; git is asked for the checkout once per process."""
    from identity import common

    return common.main_checkout() / IW.CACHE_SUBDIR


def article_files(wiki_cache: Path, store: Store) -> dict[str, str]:
    """The files of the cache's English articles by title, redirects included. The index opens every
    page the cache holds, which takes seconds, so its titles are kept in the store, under the state of
    the index file: a refreshed cache gets a new list."""
    index = (wiki_cache / IW.INDEX_FILE).stat()
    state = f"{wiki_cache.resolve()} {index.st_size} {index.st_mtime_ns}"
    kept = store.root / TITLES / f"{hashlib.sha256(state.encode('utf-8')).hexdigest()[:16]}.json"
    if not kept.is_file():
        pages = IW.WikiIndex.load(wiki_cache).by_title
        titles = {
            t: p.path.name for (lang, t), p in pages.items() if lang == "en" and not p.missing
        }
        kept.parent.mkdir(parents=True, exist_ok=True)
        partial = kept.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
        RF.write_json(partial, titles)
        with suppress(FileExistsError):  # another process made the same list meanwhile
            partial.rename(kept)
        partial.unlink(missing_ok=True)
    return dict(json.loads(kept.read_text(encoding="utf-8")))


def cached_article(url: str, wiki_cache: Path | None, store: Store) -> Reading | None:
    """An English Wikipedia article from the shared text cache, or None when the cache lacks it.

    Its file is named after the title a site gives (`tools/wiki_cache.py`). An article cached under
    another title - a redirect - is only found in the whole index (`article_files`), so that is read
    last, before a request would be made."""
    article = IW.url_page(page_url(url))
    if article is None or article[0] != "en":
        return None
    wiki_cache = wiki_cache or shared_wiki_cache()
    name = hashlib.sha1(article[1].encode("utf-8"), usedforsecurity=False).hexdigest()
    path = wiki_cache / "en" / f"{name}.json"
    if not path.is_file():
        if store.load(url) is not None:
            return None
        name = article_files(wiki_cache, store).get(article[1], "")
        if not name:
            return None
        path = wiki_cache / "en" / name
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("missing"):
        return None
    return Reading(
        f"wiki cache, revision {data['revid']} of {data['timestamp']}, fetched {data['fetched_at']} "
        "(plain text without tables and infobox; --page reads the page itself)",
        Q.normalise(data["text"]),
        partial=True,
    )


_TEXTS: dict[str, Q.Source] = {}


def page_text(content_type: str, body: bytes) -> Q.Source:
    """`quotes.page_source`, its last `KEPT_TEXTS` readings kept while the process runs: the page
    server is asked for one PDF many times, each time for other words."""
    key = f"{content_type} {hashlib.sha256(body).hexdigest()}"
    found = _TEXTS.get(key)
    if found is None:
        found = _TEXTS[key] = Q.page_source(content_type, body)
        for old in list(_TEXTS)[:-KEPT_TEXTS]:
            _TEXTS.pop(old, None)
    return found


def read(
    url: str, client: StoreClient, *, wiki_cache: Path | None = None, page: bool = False
) -> Reading:
    """A page's text as the quote check reads it: from the Wikipedia cache, the store or the web."""
    cached = None if page else cached_article(url, wiki_cache, client.store)
    if cached is not None:
        return cached
    kept = client.store.load(url)
    if kept is None and (refused := client.queue.refuses(httpx.URL(url).host)) is not None:
        raise NotRead(
            f"{refused}: none of its pages can be read here now. Take another source; that a host "
            "refuses is no finding about the site"
        )
    response = client.get(url) if kept is None else kept.response()
    if response.status_code != 200:
        raise NotRead(f"HTTP {response.status_code} from {response.url}")
    source = page_text(response.headers.get("Content-Type", ""), response.content)
    if source.failure:
        way = f" - {PLEIADES}" if httpx.URL(url).host == "pleiades.stoa.org" else ""
        raise NotRead(f"{source.failure}: {source.detail}{way}")
    origin = "fetched now" if kept is None else f"web store, fetched {kept.record['fetched_at']}"
    if str(response.url) != url:
        origin += f", final address {response.url}"
    fields = [text for name, text in source.texts if name == Q.JSON_FIELD and text]
    if not fields:
        return Reading(origin, source.texts[0][1])
    return Reading(
        f"{origin} (JSON: its strings, one a line - quote from within one line; its numbers are not "
        "shown, --find looks for them in the JSON as served)",
        "\n".join(fields),
        served=source.texts[0][1],
    )


def passages(
    text: str, wanted: Sequence[str], around: int
) -> tuple[list[tuple[int, str]], list[str]]:
    """The passages of about `around` characters that hold one of the wanted words (case and
    whitespace aside), overlapping ones joined, each with its place; and the words not found."""
    spans: list[list[int]] = []
    missing = []
    for words in wanted:
        needle = Q.normalise(words)
        if not needle:
            raise StoreError("--find needs words")
        hits = [m.span() for m in re.finditer(re.escape(needle), text, re.IGNORECASE)]
        if not hits:
            missing.append(words)
        for start, end in hits:
            margin = max(0, around - (end - start)) // 2
            spans.append([max(0, start - margin), min(len(text), end + margin)])
    joined: list[list[int]] = []
    for start, end in sorted(spans):
        if joined and start <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    return [(start, text[start:end]) for start, end in joined], missing


def render(url: str, reading: Reading, wanted: Sequence[str], around: int, limit: int) -> str:
    """What `read` prints: where the text is from and how long it is, then at most `limit`
    characters of it - and what was left out, so a cut text never looks whole."""
    text = reading.text
    out = [f"URL: {url}", f"SOURCE: {reading.origin}", f"LENGTH: {len(text)} characters", ""]
    if not wanted:
        out.append(text[:limit])
        if len(text) > limit:
            out.append(f"[CUT at {limit} of {len(text)} characters: use --find, or a larger --max]")
        return "\n".join(out)
    in_text, missing = passages(text, wanted, around)
    found = [(f"at {start}", passage) for start, passage in in_text]
    if reading.served and missing:
        in_served, missing = passages(reading.served, missing, around)
        found += [(f"at {start} of the JSON as served", passage) for start, passage in in_served]
    left = limit
    for number, (place, passage) in enumerate(found):
        if left <= 0:
            out.append(f"[{len(found) - number} more passage(s) not shown: use a larger --max]")
            break
        out.append(f"[{place}] {passage[:left]}")
        if len(passage) > left:
            out.append("[CUT: use a larger --max]")
        left -= len(passage)
    absent = "NOT IN THE CACHED TEXT, run it with --page" if reading.partial else "NOT ON THIS PAGE"
    out += [f"{absent}: {words}" for words in missing]
    return "\n".join(out)


def refusal(url: str) -> str | None:
    """Why a URL is never read for evidence: the lanes' source rule and the quote check's own."""
    from wc.answers import url_problem  # lane WC's source rule; it imports this module

    return url_problem(url) or Q.not_fetchable(url) or None


# ------------------------------------------------------------------------------ the prefetch
def site_articles(path: Path) -> list[str]:
    """The addresses of the Wikipedia articles the sites of a `titles.out` name (the read-only
    export `tools/titles.sql` prints: one JSON list after psql's own lines)."""
    from phase4.route_stage import wikipedia_title

    text = path.read_text(encoding="utf-8")
    start = re.search(r"^\[", text, re.MULTILINE)
    if start is None:
        raise StoreError(f"{path} holds no JSON list of sites")
    pages = set()
    for site in json.loads(text[start.start() :]):
        if site.get("enwiki"):
            pages.add(("en", str(site["enwiki"])))
        for part in str(site.get("source_url") or "").split():
            article = wikipedia_title(part)
            if article is not None:
                pages.add(article)
    return [IW.article_url(lang, title) for lang, title in sorted(pages)]


def prefetch(urls: Iterable[str], client: StoreClient) -> dict[str, Any]:
    """Every page not yet kept, fetched; the failures by name. Run again, it asks only those."""
    counts = {"pages": 0, "kept_before": 0, "fetched": 0}
    failed = []
    for url in urls:
        counts["pages"] += 1
        if client.store.load(url) is not None:
            counts["kept_before"] += 1
            continue
        try:
            status = client.get(url).status_code
        except httpx.HTTPError as exc:
            failed.append({"url": url, "why": f"{type(exc).__name__}: {exc}"})
            continue
        if status == 200:
            counts["fetched"] += 1
        else:
            failed.append({"url": url, "why": f"HTTP {status}"})
    return {**counts, "failed": failed}


# ------------------------------------------------------------------------------ the CLI
def parser() -> argparse.ArgumentParser:
    commands = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands.add_argument("--store", type=Path, help="another store root (default: the shared one)")
    sub = commands.add_subparsers(dest="command", required=True)
    one = sub.add_parser("read", help="print a page's text, or the passages around words")
    one.add_argument("--url", required=True)
    one.add_argument(
        "--find", nargs="+", action="extend", default=[], metavar="WORDS",
        help="show only the passages around each of these (repeatable)",
    )  # fmt: skip
    one.add_argument("--around", type=int, default=AROUND_CHARS, help="characters per passage")
    one.add_argument("--max", type=int, default=MAX_CHARS, help="characters printed at most")
    one.add_argument("--page", action="store_true", help="the page itself, not the Wikipedia cache")
    one.add_argument("--wiki-cache", type=Path, help="default: the main checkout's")
    sub.add_parser(
        "batch", help="several pages at once: on stdin one line per page, `read`'s options"
    )
    again = sub.add_parser("refresh", help="fetch one page again, as its newest version")
    again.add_argument("--url", required=True)
    many = sub.add_parser("prefetch", help="keep the Wikipedia pages the sites name (resumable)")
    many.add_argument("--sites", type=Path, required=True, help="titles.out of tools/titles.sql")
    sub.add_parser("status", help="the queue, the last hour's requests per host, the refusals")
    sub.add_parser("slim", help="keep the large PDFs of the store as their text")
    return commands


def _print(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=1))


def read_one(args: argparse.Namespace, client: StoreClient) -> tuple[int, str]:
    """What `read` prints for its options, or why it reads nothing, with its exit code."""
    problem = refusal(args.url)
    if problem is not None:
        return EXIT_REFUSED, f"REFUSED: {problem}"
    try:
        reading = read(args.url, client, wiki_cache=args.wiki_cache, page=args.page)
        return 0, render(args.url, reading, args.find, args.around, args.max)
    except (WQ.WikimediaThrottled, WQ.HostThrottled) as exc:
        return EXIT_THROTTLED, str(exc)
    except (NotRead, StoreError, httpx.HTTPError) as exc:
        return EXIT_NOT_READ, f"NOT READ: read: {exc}"


def batch(lines: Iterable[str], client: StoreClient, say: Callable[[str], None]) -> int:
    """`read` for every line of its options (as in a shell), said in their order; a page that is not
    read says why and stops no other. The exit code is the highest one."""
    commands = parser()
    pages = []
    for number, line in enumerate(lines, 1):
        if line.strip():
            try:
                pages.append(commands.parse_args(["read", *shlex.split(line)]))
            except (SystemExit, ValueError) as exc:
                raise StoreError(f"line {number} is no list of `read`'s options: {line}") from exc
    code = 0
    with ThreadPoolExecutor(BATCH_AT_ONCE) as pool:
        for number, (one, text) in enumerate(pool.map(lambda p: read_one(p, client), pages), 1):
            say(f"===== {number} of {len(pages)}: {pages[number - 1].url}\n{text}\n")
            code = max(code, one)
    return code


def run(args: argparse.Namespace, client: StoreClient) -> int:
    if args.command == "batch":
        lines = sys.stdin.buffer.read().decode("utf-8").splitlines()
        return batch(lines, client, lambda text: print(text, flush=True))
    if args.command == "read":
        code, text = read_one(args, client)
        print(text, file=sys.stderr if code else sys.stdout)
        return code
    if args.command == "status":
        _print(client.queue.status())
        return 0
    if args.command == "slim":
        _print(slim(client.store.root))
        return 0
    if args.command == "prefetch":
        result = prefetch(site_articles(args.sites), client)
        _print(result)
        return EXIT_NOT_READ if result["failed"] else 0
    problem = refusal(args.url)
    if problem is not None:
        print(f"REFUSED: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    response = client.refresh(args.url)
    _print({"url": args.url, "status": response.status_code, "kept": is_page(response)})
    return 0 if is_page(response) else EXIT_NOT_READ


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    args = parser().parse_args(argv)
    try:
        with StoreClient(root=args.store) as client:
            return run(args, client)
    except (WQ.WikimediaThrottled, WQ.HostThrottled) as exc:
        print(exc, file=sys.stderr)
        return EXIT_THROTTLED
    except (NotRead, StoreError, WQ.QueueDamaged, httpx.HTTPError) as exc:
        print(f"NOT READ: {args.command}: {exc}", file=sys.stderr)
        return EXIT_NOT_READ


if __name__ == "__main__":
    raise SystemExit(main())
