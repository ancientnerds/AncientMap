"""The one queue of the remediation's web requests, shared by all processes of this machine: the page
store and every lane client on it (`web_store.py`), the API clients (`census/fetch.Fetcher`,
`mechanical/plan.get_json`) and the evidence fetches of Phases 3 and 4 (`phase3/fetch_stage.HttpFetcher`).
Outside it are the reads of this project's own site, the model endpoints, one boundary download of the
census (`census/tests/t02_admin_country.py`) - and `tools/wiki_cache.py` of the closing run, the one
client of Wikimedia with a pace of its own: nothing else asks Wikimedia while it refreshes the cache.

Wikimedia throttles this office's address from four parallel readers on (2026-10-07), and until
2026-12-21 every process paced itself alone: four agents with `curl` were four unsynchronised
clients, so at most three agents could use the web. Here a request first gets a **turn**:

* all Wikimedia hosts are five queues, three of the pages its cache answers (`WIKIMEDIA_PAGES`: a page
  has its own by its address), one of the media files (`WIKIMEDIA_MEDIA`) and one of everything else
  (`WIKIMEDIA`), every other host is its own;
* the turns of a queue start at least `INTERVAL_SECONDS` apart (`WIKIMEDIA_INTERVAL_SECONDS` there), in
  the order they were asked for, and one at a time - the next request is sent after the running one is
  answered, so what a holder does during its turn is done before the next one starts;
* Wikimedia's own limits decide its pace (`Robot_policy` on wikitech and `Wikimedia_APIs/Rate_limits` on
  mediawiki.org, both read 2026-12-22): the Action API one request at a time, below 5 a second and 200
  a minute, 5 seconds of rest after an answer that took more than one; pages at `/wiki/<title>` below
  20 a second and 10 at a time; media files 2 at a time; the limits count all Wikimedia sites together;
* a throttle stops the queue for the whole machine (`Queue.block`): HTTP 429, any answer with a
  `Retry-After` (MediaWiki's `maxlag` answers one with HTTP 200), and Wikimedia's "respect our robot
  policy" 403, which is about the client and not about the page.

The state is one SQLite file (`<store>/queue.sqlite3`), because its write lock is the operating
system's: a killed process never leaves it locked. A waiter states in its row until when it is alive
and a holder renews its lease (`LEASE_SECONDS`) from a thread, so a crash costs the others at most
that long. The file is bookkeeping, not evidence: it can be deleted while nothing runs, and one a
power cut damaged says so (`QueueDamaged`).

`QueuedTransport` puts the queue under any `httpx.Client`; every redirect hop takes a turn of its own
host. What reaches the socket is `RequestsWire`: measured 2026-09-26 with the same User-Agent,
`requests` is answered by hosts that refuse httpx (`wc/answers.FETCH_MEASURED`), and none the other
way round.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import httpx
import requests
import urllib3
from requests.adapters import DEFAULT_CA_BUNDLE_PATH, HTTPAdapter
from urllib3.util.ssl_ import create_urllib3_context

#: Seconds between the starts of two turns of one queue.
INTERVAL_SECONDS = 1.0
#: The same for a Wikimedia queue: at most 150 requests a minute from each.
WIKIMEDIA_INTERVAL_SECONDS = 0.4
#: An answer of the Action API that took longer than this is followed by that long a rest. What counts
#: is the server's time (`_TimedConnection`): on a busy machine the connection alone takes a second.
SLOW_SECONDS, SLOW_REST_SECONDS = 1.0, 5.0
#: A larger file is not read: a PDF of 1.3 GB held the reader for ten minutes on 2026-12-22.
MAX_BODY_BYTES = 250_000_000
#: How long a request waits for its turn, throttles included, before it says so.
WAIT_SECONDS = 600.0
#: A holder that does not renew its turn for this long is dead.
LEASE_SECONDS = 30.0
#: How long a throttle without a (readable) `Retry-After` stops its queue. A chosen number.
DEFAULT_BLOCK_SECONDS = 60.0
#: A waiter looks at the queue at least this often, and counts as alive that long past its next look.
MAX_POLL_SECONDS = 5.0
MIN_POLL_SECONDS = 0.05
WAITER_GRACE_SECONDS = 15.0
#: A host that refused so many requests in a row within that time is not asked for a reader's page.
REFUSING_AFTER, REFUSING_SECONDS = 8, 6 * 3600.0
#: How long a process waits for another one's write to the queue file.
SQLITE_TIMEOUT_SECONDS = 60.0

#: The queue of Wikimedia's API, the one of its files and those of the pages its cache answers.
WIKIMEDIA, WIKIMEDIA_MEDIA = "wikimedia", "wikimedia media"
WIKIMEDIA_PAGES = ("wikimedia pages 1", "wikimedia pages 2", "wikimedia pages 3")
_WIKIMEDIA_QUEUES = (WIKIMEDIA, WIKIMEDIA_MEDIA, *WIKIMEDIA_PAGES)
#: A page at `/wiki/`: an article, or the data of a Wikidata item; no other special page.
_CACHED_PAGE = re.compile(r"/wiki/(?!Special:)|/wiki/Special:EntityData/")
_WIKIMEDIA_HOST = re.compile(
    r"(?:^|\.)(?:wikipedia|wikimedia|wikidata|wiktionary|wikisource|wikivoyage|wikibooks|wikiquote|"
    r"wikinews|wikiversity|mediawiki|wikimediafoundation)\.org\Z"
)
_ROBOT_POLICY = b"robot policy"

STORE_SUBDIR = Path("output") / "remediation" / "cache" / "web_store"
QUEUE_FILE = "queue.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS waiting (
  ticket INTEGER PRIMARY KEY AUTOINCREMENT, queue TEXT NOT NULL, alive_until REAL NOT NULL);
CREATE TABLE IF NOT EXISTS turns (
  queue TEXT PRIMARY KEY, started REAL NOT NULL DEFAULT 0, holder INTEGER,
  held_until REAL NOT NULL DEFAULT 0, blocked_until REAL NOT NULL DEFAULT 0, why TEXT);
CREATE TABLE IF NOT EXISTS requests (
  at REAL NOT NULL, queue TEXT NOT NULL, host TEXT NOT NULL, url TEXT NOT NULL, status INTEGER,
  refused TEXT);
CREATE INDEX IF NOT EXISTS requests_at ON requests (at);
"""


class NoTurn(RuntimeError):
    """The queue gave no turn in time: the message says why and until when."""


class QueueDamaged(RuntimeError):
    """The queue file is no database any more (it is written without waiting for the disk)."""


class WikimediaThrottled(RuntimeError):
    """Wikimedia told this machine to wait, for longer than a request waits. Not an
    `httpx.HTTPError` on purpose: the callers record those as "this page failed", and a throttle is
    never a finding about a page. It stops the command, which is run again."""


class HostThrottled(httpx.TransportError):
    """Another host told this machine to wait: a failed fetch of its pages, like a timeout."""


class TooLarge(httpx.TransportError):
    """A file over `MAX_BODY_BYTES`: a failed fetch of that page, and nothing about its host."""


def store_root() -> Path:
    """`output/remediation/cache/web_store` of the main checkout, so every worktree shares it."""
    from identity import common  # imports the harvest tools, which import this module

    return common.main_checkout() / STORE_SUBDIR


def queue_of(host: str) -> str:
    """The queue a host's requests wait in."""
    host = host.lower()
    return WIKIMEDIA if _WIKIMEDIA_HOST.search(host) else host


def queue_for(url: httpx.URL) -> str:
    """The queue a request waits in: its host's; at Wikimedia the one of the files, one of the pages
    (without a query: with one the cache does not answer) or the one of everything else."""
    queue = queue_of(url.host)
    if queue != WIKIMEDIA:
        return queue
    if url.host == "upload.wikimedia.org":
        return WIKIMEDIA_MEDIA
    if url.query or not _CACHED_PAGE.match(url.path):
        return WIKIMEDIA
    return WIKIMEDIA_PAGES[zlib.crc32(str(url).encode()) % len(WIKIMEDIA_PAGES)]


def _utc(stamp: float) -> str:
    return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Queue:
    """The machine's turns (`turn`), its throttles (`block`) and its request log (`log`)."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._root = root
        self._clock = clock
        self._sleep = sleep
        self._ready = False

    @property
    def path(self) -> Path:
        if self._root is None:
            self._root = store_root()
        return self._root / QUEUE_FILE

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One short exclusive transaction; `QueueDamaged` when the file is no database."""
        try:
            with self._transaction() as db:
                yield db
        except sqlite3.DatabaseError as exc:
            # the low byte is the primary code; a busy or full disk is another error and stays one
            code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
            if code not in (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT):
                raise
            raise QueueDamaged(
                f"{self.path} is damaged ({exc}): delete it while nothing runs, it holds only the "
                "queue and the request log"
            ) from exc

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        """The connection is per call: a thread owns its own."""
        path = self.path
        if not self._ready:
            path.parent.mkdir(parents=True, exist_ok=True)
        with closing(
            sqlite3.connect(path, timeout=SQLITE_TIMEOUT_SECONDS, isolation_level=None)
        ) as db:
            # the state is worth nothing after a power cut, so no write waits for the disk, and the undo
            # journal stays in memory: a file made and deleted per poll wrote 10 GB in five hours, each
            # time into other clusters, which Windows then kept a second time in its shadow copies
            db.execute("PRAGMA synchronous=OFF")
            db.execute("PRAGMA journal_mode=MEMORY").fetchone()
            db.execute("BEGIN IMMEDIATE")
            try:
                if not self._ready:
                    for statement in _SCHEMA.split(";"):
                        db.execute(statement)
                    self._ready = True
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    # ------------------------------------------------------------------------------ the turn
    @contextmanager
    def turn(
        self, queue: str, *, interval: float = INTERVAL_SECONDS, wait_seconds: float = WAIT_SECONDS
    ) -> Iterator[None]:
        """Hold the queue's one turn for the block; `NoTurn` when it does not come in time."""
        with self._write() as db:
            now = self._clock()
            db.execute("DELETE FROM waiting WHERE alive_until < ?", (now,))
            db.execute("INSERT OR IGNORE INTO turns (queue) VALUES (?)", (queue,))
            ticket = db.execute(
                "INSERT INTO waiting (queue, alive_until) VALUES (?, ?)",
                (queue, now + WAITER_GRACE_SECONDS),
            ).lastrowid
        try:
            self._await(queue, int(ticket or 0), interval, now + wait_seconds)
        except BaseException:
            with self._write() as db:
                db.execute("DELETE FROM waiting WHERE ticket = ?", (ticket,))
            raise
        done = threading.Event()
        keeper = threading.Thread(target=self._keep, args=(ticket, done), daemon=True)
        keeper.start()
        try:
            yield
        finally:
            done.set()
            keeper.join()
            with self._write() as db:
                db.execute(
                    "UPDATE turns SET holder = NULL, held_until = 0 WHERE holder = ?", (ticket,)
                )

    def _await(self, queue: str, ticket: int, interval: float, deadline: float) -> None:
        while True:
            with self._write() as db:
                now = self._clock()
                # a time ahead of now is from before the clock was set back: it counts as now, so
                # that costs an interval and not the hours until the clock catches up
                db.execute(
                    "UPDATE turns SET started = min(started, ?), held_until = min(held_until, ?) "
                    "WHERE queue = ?",
                    (now, now + LEASE_SECONDS, queue),
                )
                started, holder, held_until, blocked_until, why = db.execute(
                    "SELECT started, holder, held_until, blocked_until, why FROM turns "
                    "WHERE queue = ?",
                    (queue,),
                ).fetchone()
                ahead = db.execute(
                    "SELECT count(*) FROM waiting WHERE queue = ? AND ticket < ? "
                    "AND alive_until >= ?",
                    (queue, ticket, now),
                ).fetchone()[0]
                if blocked_until > deadline:
                    raise NoTurn(f"{queue} is stopped until {_utc(blocked_until)} ({why})")
                if now > deadline:
                    raise NoTurn(f"{queue} gave no turn in time, {ahead} request(s) are ahead")
                held = holder is not None and held_until > now
                due = max(started + interval, blocked_until)
                if not ahead and not held and due <= now:
                    db.execute("DELETE FROM waiting WHERE ticket = ?", (ticket,))
                    db.execute(
                        "UPDATE turns SET holder = ?, started = ?, held_until = ? WHERE queue = ?",
                        (ticket, now, now + LEASE_SECONDS, queue),
                    )
                    return
                # nobody's turn comes before those ahead had theirs, one interval each
                pause = min(max(due - now + ahead * interval, MIN_POLL_SECONDS), MAX_POLL_SECONDS)
                # a machine that slept longer than the grace lost its row: it gets its place back
                db.execute(
                    "INSERT OR REPLACE INTO waiting (ticket, queue, alive_until) VALUES (?, ?, ?)",
                    (ticket, queue, now + pause + WAITER_GRACE_SECONDS),
                )
            self._sleep(pause)

    def _keep(self, ticket: int, done: threading.Event) -> None:
        while not done.wait(LEASE_SECONDS / 3):
            with self._write() as db:
                db.execute(
                    "UPDATE turns SET held_until = ? WHERE holder = ?",
                    (self._clock() + LEASE_SECONDS, ticket),
                )

    # ------------------------------------------------------------------------------ the records
    def block(self, queue: str, seconds: float, why: str) -> None:
        """Stop a queue for `seconds` from now; an earlier, longer stop stands."""
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO turns (queue) VALUES (?)", (queue,))
            until = self._clock() + seconds
            db.execute(
                "UPDATE turns SET blocked_until = ?, why = ? WHERE queue = ? AND blocked_until < ?",
                (until, why, queue, until),
            )

    def log(self, queue: str, host: str, url: str, status: int | None, refused: str | None) -> None:
        with self._write() as db:
            db.execute(
                "INSERT INTO requests VALUES (?, ?, ?, ?, ?, ?)",
                (self._clock(), queue, host, url, status, refused),
            )

    def refuses(self, host: str) -> str | None:
        """Why no page of this host can be read here for now: none of its last `REFUSING_AFTER`
        requests of the last hours was answered (401, 403, 429, 451, or no answer at all)."""
        with self._write() as db:
            last = db.execute(
                "SELECT status FROM requests WHERE at > ? AND host = ? ORDER BY at DESC LIMIT ?",
                (self._clock() - REFUSING_SECONDS, host, REFUSING_AFTER),
            ).fetchall()
        statuses = {status for (status,) in last}
        if len(last) < REFUSING_AFTER or statuses - {None, 401, 403, 429, 451}:
            return None
        how = ", ".join(sorted("no answer" if s is None else f"HTTP {s}" for s in statuses))
        return f"{host} refused each of the last {REFUSING_AFTER} requests of this machine ({how})"

    def status(self, *, last_refusals: int = 20) -> dict[str, Any]:
        """The queues with a waiter, a holder or a stop, the last hour's requests per host and the
        last day's refusals."""
        with self._write() as db:
            now = self._clock()
            waiting = dict(
                db.execute(
                    "SELECT queue, count(*) FROM waiting WHERE alive_until >= ? GROUP BY queue",
                    (now,),
                )
            )
            queues = {}
            for queue, holder, held_until, blocked_until, why in db.execute(
                "SELECT queue, holder, held_until, blocked_until, why FROM turns ORDER BY queue"
            ):
                held, blocked = holder is not None and held_until > now, blocked_until > now
                if waiting.get(queue) or held or blocked:
                    queues[queue] = {
                        "waiting": waiting.get(queue, 0),
                        "running": held,
                        "stopped_until": _utc(blocked_until) if blocked else None,
                        "why": why if blocked else None,
                    }
            hour = dict(
                db.execute(
                    "SELECT host, count(*) FROM requests WHERE at > ? GROUP BY host "
                    "ORDER BY count(*) DESC, host",
                    (now - 3600,),
                )
            )
            wikimedia = db.execute(
                "SELECT count(*) FROM requests WHERE at > ? AND queue LIKE ?",
                (now - 3600, WIKIMEDIA + "%"),
            ).fetchone()[0]
            refusals = db.execute(
                "SELECT at, host, status, refused, url FROM requests WHERE at > ? "
                "AND refused IS NOT NULL ORDER BY at DESC",
                (now - 86400,),
            ).fetchall()
        return {
            "waiting": sum(waiting.values()),
            "queues": queues,
            "requests_last_hour": hour,
            "wikimedia_last_hour": wikimedia,
            "refusals_last_day": len(refusals),
            "last_refusals": [
                {"at": _utc(at), "host": host, "status": status, "why": why, "url": url}
                for at, host, status, why, url in refusals[:last_refusals]
            ],
        }


# ------------------------------------------------------------------------------ the transport
def retry_after(value: str | None, now: float) -> float | None:
    """The seconds a `Retry-After` header asks for (seconds or an HTTP date), `DEFAULT_BLOCK_SECONDS`
    for one that says neither, `None` without a header."""
    if value is None:
        return None
    if re.fullmatch(r"\d{1,9}", value.strip()):
        return max(1.0, float(value))
    try:
        return max(1.0, parsedate_to_datetime(value).timestamp() - now)
    except ValueError:
        return DEFAULT_BLOCK_SECONDS


def throttle(response: httpx.Response, queue: str, now: float) -> float | None:
    """How long this answer stops its queue, or `None` for an answer about the page itself."""
    asked = retry_after(response.headers.get("Retry-After"), now)
    if asked is not None:
        return asked
    policy = (
        queue in _WIKIMEDIA_QUEUES
        and response.status_code == 403
        and _ROBOT_POLICY in response.content.lower()
    )
    return DEFAULT_BLOCK_SECONDS if response.status_code == 429 or policy else None


class _TimedConnection(urllib3.connection.HTTPSConnection):
    """Notes on its answer how long the server took: from the request, which a pool sends when the
    connection stands, to the answer's head."""

    def request(self, *args: Any, **kwargs: Any) -> None:
        self._asked = time.monotonic()
        super().request(*args, **kwargs)

    def getresponse(self) -> urllib3.HTTPResponse:
        answer = super().getresponse()
        answer.server_seconds = time.monotonic() - self._asked
        return answer


class _TimedPool(urllib3.HTTPSConnectionPool):
    ConnectionCls = _TimedConnection


class _Adapter(HTTPAdapter):
    """`requests`' adapter with timed connections and one TLS context for all of them: urllib3 makes
    one per connection, and reading the certificates into it costs more than the connection."""

    def init_poolmanager(
        self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any
    ) -> None:
        context = create_urllib3_context()  # it requires a valid certificate of the asked host
        context.load_verify_locations(DEFAULT_CA_BUNDLE_PATH)
        super().init_poolmanager(connections, maxsize, block, ssl_context=context, **pool_kwargs)
        manager = self.poolmanager
        manager.pool_classes_by_scheme = {**manager.pool_classes_by_scheme, "https": _TimedPool}

    def cert_verify(self, conn: Any, url: str, verify: Any, cert: Any) -> None:
        """The context holds the certificates: a path here would be read again for every connection."""
        conn.cert_reqs = "CERT_REQUIRED"


def _limited_body(raw: Any, request: httpx.Request) -> bytes:
    """The body as it is served, read in parts so that one over the limit ends early."""
    parts, read, size = [], 0, raw.length_remaining or 0
    while size <= MAX_BODY_BYTES and (part := raw.read(1_000_000, decode_content=False)):
        parts.append(part)
        read += len(part)
        size = max(size, read)
    if size > MAX_BODY_BYTES:
        raw.close()
        limit = MAX_BODY_BYTES // 1_000_000
        raise TooLarge(
            f"the file has more than {limit} MB and is not read here: take another source, or the "
            "chapter or article of its own",
            request=request,
        )
    return b"".join(parts)


class RequestsWire(httpx.BaseTransport):
    """One request over `requests`' own connection pool: no redirect, no cookie jar, the headers of
    the httpx client. Its failures are httpx's, so a caller knows one family of errors."""

    @cached_property
    def _adapter(self) -> HTTPAdapter:
        return _Adapter()  # at the first request: a page from the store needs none

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        limits = request.extensions.get("timeout", {})
        try:
            answer = self._adapter.send(
                requests.Request(
                    request.method,
                    str(request.url),
                    headers=dict(request.headers),
                    data=request.read() or None,
                ).prepare(),
                stream=True,
                timeout=(limits.get("connect"), limits.get("read")),
            )
            body = _limited_body(answer.raw, request)
        except requests.exceptions.ConnectTimeout as exc:
            raise httpx.ConnectTimeout(str(exc), request=request) from exc
        except (requests.exceptions.Timeout, urllib3.exceptions.ReadTimeoutError) as exc:
            raise httpx.ReadTimeout(str(exc), request=request) from exc
        except (
            requests.exceptions.InvalidURL,
            requests.exceptions.InvalidSchema,
            requests.exceptions.MissingSchema,
        ) as exc:
            raise httpx.UnsupportedProtocol(str(exc), request=request) from exc
        except requests.exceptions.ConnectionError as exc:
            raise httpx.ConnectError(str(exc), request=request) from exc
        except (requests.exceptions.RequestException, urllib3.exceptions.HTTPError) as exc:
            raise httpx.RemoteProtocolError(str(exc), request=request) from exc
        # http.client reads a header as Latin-1; httpx would write a str as ASCII and refuse a file name
        headers = [
            (k.encode("latin-1"), v.encode("latin-1")) for k, v in answer.raw.headers.items()
        ]
        answer.close()
        timed = getattr(answer.raw, "server_seconds", None)  # plain http is not timed
        return httpx.Response(
            answer.status_code,
            headers=headers,
            content=body,
            request=request,
            extensions={} if timed is None else {"server_seconds": timed},
        )

    def close(self) -> None:
        self._adapter.close()


class QueuedTransport(httpx.BaseTransport):
    """Every request of a client in its host's queue, answered and read within its turn.

    A throttled Wikimedia request is asked again after the stop, so none is lost; when the stop
    outlasts `wait_seconds` it raises `WikimediaThrottled`. Another host's 429 goes to the caller as
    the answer it is, and that host's next request waits the stop out."""

    def __init__(
        self,
        wire: httpx.BaseTransport | None = None,
        queue: Queue | None = None,
        *,
        wait_seconds: float = WAIT_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.wire = wire or RequestsWire()
        self.queue = queue or Queue()
        self._wait_seconds = wait_seconds
        self._clock = clock

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host, url = request.url.host, str(request.url)
        queue = queue_for(request.url)
        ours = queue in _WIKIMEDIA_QUEUES
        interval = WIKIMEDIA_INTERVAL_SECONDS if ours else INTERVAL_SECONDS
        deadline = self._clock() + self._wait_seconds
        while True:
            try:
                left = deadline - self._clock()
                with self.queue.turn(queue, interval=interval, wait_seconds=left):
                    try:
                        response = self.wire.handle_request(request)
                        response.read()
                    except httpx.HTTPError as exc:
                        self.queue.log(queue, host, url, None, f"{type(exc).__name__}: {exc}")
                        raise
                    pause = throttle(response, queue, self._clock())
                    refused = None
                    if pause is not None:
                        refused = f"HTTP {response.status_code}, wait {pause:.0f} s"
                        for stopped in _WIKIMEDIA_QUEUES if ours else (queue,):
                            self.queue.block(stopped, pause, refused)
                    elif response.status_code in (401, 403, 451) or response.status_code >= 500:
                        refused = f"HTTP {response.status_code}"
                    elif (
                        ours
                        and request.url.path.endswith("/api.php")
                        and response.extensions.get("server_seconds", 0.0) > SLOW_SECONDS
                    ):
                        self.queue.block(queue, SLOW_REST_SECONDS, "a slow answer of the API")
                    self.queue.log(queue, host, url, response.status_code, refused)
            except NoTurn as exc:
                why = f"THROTTLED, nothing was read from {url}: {exc}. Run this again then."
                if ours:
                    raise WikimediaThrottled(why) from exc
                raise HostThrottled(why, request=request) from exc
            if pause is None or not ours:
                return response

    def close(self) -> None:
        self.wire.close()
