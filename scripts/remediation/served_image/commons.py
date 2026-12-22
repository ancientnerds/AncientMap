"""The Commons API as the served-image lane asks it: read-only, paced, cached, one attempt each.

Three questions, each verified live on 2026-09-26 against `commons.wikimedia.org/w/api.php` with
the lanes' User-Agent (`research_web.USER_AGENT`):

* `prop=categories` for `File:` titles - the file's categories, the `normalized` and `redirects`
  chains the API applied (a renamed file answers under its new title), `missing: true` for a file
  that does not exist. `cllimit=max` caps a response at 500 categories across the batch, so the
  answer comes in pieces joined by `continue` (T10 measured the same, `_page_records`).
* `list=categorymembers` with `cmtype=file` - a category's files, in the API's own order. That is
  every file, not only pictures: TIFFs, PDFs, DjVu scans, videos and sounds too.
* `prop=imageinfo` with `iiurlwidth` - the original's URL, its MIME type and a rendering of the
  requested width (`thumburl`). Both URLs carry `utm_*` parameters since 2026; they are dropped
  (`plain_url`). A `thumburl` is no proof of a picture - measured on 2026-09-26: a TIFF, a PDF, a
  WebM video and a DjVu scan each answer a JPEG rendering (a page or a frame), and an MP3 and a
  FLAC answer Commons' file-type icon (`file-type-icons/fileicon-ogg.png`). The MIME type decides.

**What a page can show** (`picture_url`): a still image, through its rendering at `RENDER_WIDTH` -
the bytes the vision stage downloads and the agent judges, and the URL the lane stores. An original
is never stored: a TIFF is no `<img>` source, and a JPEG original runs to 9.0-20.1 MB (measured on
2026-09-26: the first 12 files of Category:Casa Grande Ruins National Monument, each 6,720 px
wide), while the API answers each at 1280 px - one of Wikimedia's standard widths
(`wiki_image_downloader.COMMONS_BUCKETS`), which Commons serves.

Answers are kept under the run directory (`commons/*.json`, the bytes under `commons/files/`), so a
repeated command asks nothing twice. A failed request raises: "Commons did not answer" is never
turned into "no category" or "no file".
"""

from __future__ import annotations

import hashlib
import json
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[3]
for _path in (ROOT, ROOT / "scripts" / "remediation"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from pipeline.utils.http import is_public_http_url  # noqa: E402 - Lyra's own SSRF check
from pipeline.utils.mediawiki import dereference  # noqa: E402
from served_image.state import StateError, canonical_file  # noqa: E402

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
#: A Wikipedia's API: the candidate search reads an article's lead image and its images, from the
#: English edition and from the site's articles in other languages.
WIKIPEDIA_HOST = ".wikipedia.org"
WIKIPEDIA_API = "https://{language}" + WIKIPEDIA_HOST + "/w/api.php"
#: Titles per `prop=` query - the API's own limit for a client without the bot right.
TITLES_PER_QUERY = 50
#: A continuation chain longer than this is refused rather than recorded half.
MAX_CONTINUATIONS = 40
#: Seconds between two requests to one host (Wikimedia's robot policy asks for serial requests).
PACE_SECONDS = 1.0
#: The rendering width the vision stages look at, and the width a stored URL names (a Commons
#: standard thumbnail step, `wiki_image_downloader.COMMONS_BUCKETS`).
RENDER_WIDTH = 1280

OK = "ok"
MISSING = "missing"

#: The files a page can show as a picture: still images, each through its Commons rendering. A PDF
#: or DjVu scan (`image/vnd.djvu`), a video and a sound are none - Commons renders a page or a
#: frame of some of them, but that is not a picture of a site.
STILL_IMAGE_MIMES = frozenset(
    {"image/jpeg", "image/png", "image/gif", "image/webp", "image/tiff", "image/svg+xml"}
)


#: Commons' search answers this while its pool is full ("Please try again later"): the same query is
#: sent again after a pause instead of ending the run (2026-12-22: 60 of 150 sites in two hours).
BUSY_CODE = "cirrussearch-too-busy-error"
BUSY_WAIT_SECONDS = 15.0
BUSY_TRIES = 40


class CommonsError(StateError):
    """Commons did not answer the question. Nothing is recorded for it."""


class Unfetchable(CommonsError):
    """The address itself says no: it refuses the connection, answers that the resource is gone or
    forbidden (`GONE_STATUSES`), or serves no bytes. A timeout, HTTP 429 or a 5xx is not this - it
    is a `CommonsError` that stops the command, to be run again."""


class Unreachable(Unfetchable):
    """The connection failed (`REFUSED`): the host is gone, or the network was for a moment."""


#: The HTTP answers that say the resource will not be served to us, whenever we ask.
GONE_STATUSES = frozenset({400, 401, 403, 404, 410, 451})
#: The transport failures that say the host refuses us, not that it is slow.
REFUSED = (httpx.ConnectError, httpx.RemoteProtocolError, httpx.UnsupportedProtocol)


def plain_url(url: str) -> str:
    """A Commons URL without its query and fragment (the `utm_*` tracking of 2026)."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def canonical_category(name: str) -> str:
    """A category name in MediaWiki's title form, without the `Category:` prefix."""
    text = name.strip()
    if text[:9].lower() == "category:":
        text = text[9:]
    return canonical_file(text)


@dataclass(frozen=True)
class FileInfo:
    """What Commons says about one file: `ok` with its title and categories, or `missing`."""

    status: str
    title: str | None
    categories: tuple[str, ...]


def picture_url(info: Mapping[str, Any]) -> str | None:
    """The URL a page shows for a file (`Commons.imageinfo`'s answer): the rendering of a still
    image - or None for a file Commons does not hold, one that is no still image, or one without a
    rendering."""
    if info["status"] != OK or info.get("mime") not in STILL_IMAGE_MIMES:
        return None
    return info["render_url"]


class Commons:
    """The Commons questions of the lane, answered from the cache or asked once."""

    def __init__(
        self,
        cache: Path,
        client: httpx.Client,
        *,
        pace: float = PACE_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cache = cache
        self.client = client
        self.pace = pace
        self.sleep = sleep
        self.clock = clock
        self._last: dict[str, float] = {}
        # Two workers may share one instance (the candidate search runs at most two sites at a
        # time): the pace lock keeps two requests of one host `pace` seconds apart, the cache lock
        # keeps two writers from tearing one cache file.
        self._pace_lock = threading.Lock()
        self._cache_lock = threading.Lock()

    # ------------------------------------------------------------------------ transport
    def _wait(self, url: str) -> None:
        host = urlsplit(url).hostname or ""
        if host.endswith(WIKIPEDIA_HOST):
            # one operator serves every language edition: they share one pace, or an article in
            # eight languages would be eight requests at once
            host = WIKIPEDIA_HOST
        with self._pace_lock:
            last = self._last.get(host)
            if last is not None and last + self.pace > self.clock():
                self.sleep(last + self.pace - self.clock())
            self._last[host] = self.clock()

    def get(self, url: str) -> httpx.Response:
        self._wait(url)
        try:
            response = self.client.get(url)
        except REFUSED as exc:
            raise Unreachable(f"{url}: {type(exc).__name__}: {exc}") from exc
        except httpx.HTTPError as exc:
            raise CommonsError(f"{url}: {type(exc).__name__}: {exc}") from exc
        if response.status_code in GONE_STATUSES:
            raise Unfetchable(f"{response.url}: HTTP {response.status_code}")
        if response.status_code != 200:
            raise CommonsError(f"{response.url}: HTTP {response.status_code}")
        return response

    def api(self, params: Mapping[str, Any], url: str = COMMONS_API) -> dict[str, Any]:
        """One API query, sent as a POST: 50 long titles in a GET line answer HTTP 414 (T09
        measured it), and the API reads a query from a form body just the same. `url` is the
        wiki's API: Commons' by default, a Wikipedia's (`WIKIPEDIA_API`) for an article's images."""
        data = {"format": "json", "formatversion": 2, **params}
        tries = 0
        while True:
            tries += 1
            self._wait(url)
            try:
                response = self.client.post(url, data=data)
            except httpx.HTTPError as exc:
                raise CommonsError(f"{url}: {type(exc).__name__}: {exc}") from exc
            if response.status_code != 200:
                raise CommonsError(f"{url}: HTTP {response.status_code} for {dict(params)}")
            body = response.json()
            if "error" not in body:
                return body
            if body["error"].get("code") != BUSY_CODE or tries == BUSY_TRIES:
                raise CommonsError(f"{url} refused {dict(params)}: {body['error']}")
            self.sleep(BUSY_WAIT_SECONDS)

    # ------------------------------------------------------------------------ the cache
    def _load(self, name: str) -> dict[str, Any]:
        path = self.cache / f"{name}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def _save(self, name: str, data: Mapping[str, Any]) -> None:
        """Merge `data` into the cache file: keys are only ever added, so a second worker's
        entries survive the write of the first."""
        self.cache.mkdir(parents=True, exist_ok=True)
        path = self.cache / f"{name}.json"
        with self._cache_lock:
            merged = {**self._load(name), **data}
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(merged, ensure_ascii=False, sort_keys=True, indent=1) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            tmp.replace(path)

    # ------------------------------------------------------------------------ categories
    def categories(self, files: Iterable[str]) -> dict[str, FileInfo]:
        """Each file's categories (title form, no prefix), asked in batches of 50 titles."""
        cached = self._load("categories")
        wanted = sorted({canonical_file(f) for f in files})
        todo = [f for f in wanted if f not in cached]
        for start in range(0, len(todo), TITLES_PER_QUERY):
            batch = todo[start : start + TITLES_PER_QUERY]
            cached.update(self._categories_batch(batch))
            self._save("categories", cached)
        out: dict[str, FileInfo] = {}
        for name in wanted:
            entry = cached[name]
            out[name] = FileInfo(entry["status"], entry["title"], tuple(entry["categories"]))
        return out

    def _categories_batch(self, files: list[str]) -> dict[str, dict[str, Any]]:
        params: dict[str, Any] = {
            "action": "query",
            "prop": "categories",
            "cllimit": "max",
            "redirects": 1,
            "titles": "|".join(f"File:{f}" for f in files),
        }
        pages: dict[str, dict[str, Any]] = {}
        mapping: dict[str, str] = {}
        for _ in range(MAX_CONTINUATIONS):
            body = self.api(params)
            query = body.get("query") or {}
            for page in query.get("pages") or []:
                rec = pages.setdefault(page["title"], {"missing": False, "categories": []})
                gone = bool(page.get("missing")) or bool(page.get("invalid"))
                rec["missing"] = rec["missing"] or gone
                rec["categories"] += [c["title"] for c in page.get("categories") or []]
            for entry in (query.get("normalized") or []) + (query.get("redirects") or []):
                mapping[entry["from"]] = entry["to"]
            if "continue" not in body:
                break
            params.update(body["continue"])
        else:
            raise CommonsError(f"categories of {files[0]!r}...: continuation past the limit")
        out: dict[str, dict[str, Any]] = {}
        for name in files:
            title = dereference(f"File:{name}", mapping)
            page = pages.get(title)
            if page is None:
                raise CommonsError(f"Commons answered nothing for File:{name}")
            if page["missing"]:
                out[name] = {"status": MISSING, "title": None, "categories": []}
                continue
            cats = sorted({canonical_category(c) for c in page["categories"]})
            out[name] = {"status": OK, "title": canonical_file(title), "categories": cats}
        return out

    # ------------------------------------------------------------------------ members
    def members(self, category: str, limit: int) -> list[str]:
        """The first `limit` files of a category, in the API's order (title form)."""
        key = canonical_category(category)
        cached = self._load("members")
        entry = cached.get(key)
        if entry is None or entry["limit"] < limit:
            body = self.api(
                {
                    "action": "query",
                    "list": "categorymembers",
                    "cmtitle": f"Category:{key}",
                    "cmtype": "file",
                    "cmlimit": limit,
                }
            )
            found = [canonical_file(m["title"]) for m in body["query"]["categorymembers"]]
            entry = {"limit": limit, "files": found}
            cached[key] = entry
            self._save("members", cached)
        return list(entry["files"])[:limit]

    # ------------------------------------------------------------------------ files
    def imageinfo(self, files: Iterable[str]) -> dict[str, dict[str, Any]]:
        """Each file's original URL and its `RENDER_WIDTH` rendering (query stripped), or
        `{"status": "missing"}` for a file Commons does not hold."""
        cached = self._load("imageinfo")
        wanted = sorted({canonical_file(f) for f in files})
        todo = [f for f in wanted if f not in cached]
        for start in range(0, len(todo), TITLES_PER_QUERY):
            batch = todo[start : start + TITLES_PER_QUERY]
            body = self.api(
                {
                    "action": "query",
                    "prop": "imageinfo",
                    "iiprop": "url|mime|size|sha1",
                    "iiurlwidth": RENDER_WIDTH,
                    "redirects": 1,
                    "titles": "|".join(f"File:{f}" for f in batch),
                }
            )
            query = body.get("query") or {}
            mapping = {
                e["from"]: e["to"]
                for e in (query.get("normalized") or []) + (query.get("redirects") or [])
            }
            pages = {p["title"]: p for p in query.get("pages") or []}
            for name in batch:
                page = pages.get(dereference(f"File:{name}", mapping))
                if page is None:
                    raise CommonsError(f"Commons answered no imageinfo for File:{name}")
                if page.get("missing") or not page.get("imageinfo"):
                    cached[name] = {"status": MISSING}
                    continue
                info = page["imageinfo"][0]
                thumb = info.get("thumburl")
                cached[name] = {
                    "status": OK,
                    "title": canonical_file(page["title"]),
                    "url": plain_url(info["url"]),
                    # no rendering is no rendering: the original is never taken for one
                    "render_url": plain_url(thumb) if thumb else None,
                    "mime": info.get("mime"),
                    "sha1": info.get("sha1"),
                }
            self._save("imageinfo", cached)
        return {f: cached[f] for f in wanted}

    def sizes(self, files: Iterable[str]) -> dict[str, tuple[int, int]]:
        """Each file's own `width x height`, or `(0, 0)` for one Commons does not hold.

        `imageinfo` asks for `url|mime|size|sha1` and so **never** returns a size: the API sends
        the pixel dimensions only with `dimensions` in `iiprop`. Measured 2026-10-06 while the
        candidate search was being built - 164 candidates, every one of them 0x0 until this method
        asked again.
        """
        cached = self._load("sizes")
        wanted = sorted({canonical_file(f) for f in files})
        todo = [f for f in wanted if f not in cached]
        for start in range(0, len(todo), TITLES_PER_QUERY):
            batch = todo[start : start + TITLES_PER_QUERY]
            body = self.api(
                {
                    "action": "query",
                    "prop": "imageinfo",
                    "iiprop": "size|dimensions",
                    "redirects": 1,
                    "titles": "|".join(f"File:{f}" for f in batch),
                }
            )
            query = body.get("query") or {}
            mapping = {
                e["from"]: e["to"]
                for e in (query.get("normalized") or []) + (query.get("redirects") or [])
            }
            pages = {p["title"]: p for p in query.get("pages") or []}
            for name in batch:
                page = pages.get(dereference(f"File:{name}", mapping))
                if page is None:
                    raise CommonsError(f"Commons answered no imageinfo for File:{name}")
                if page.get("missing") or not page.get("imageinfo"):
                    cached[name] = [0, 0]
                    continue
                cached[name] = [
                    int(page["imageinfo"][0].get("width") or 0),
                    int(page["imageinfo"][0].get("height") or 0),
                ]
            self._save("sizes", cached)
        return {f: (int(cached[f][0]), int(cached[f][1])) for f in wanted}

    def search(self, term: str, limit: int) -> list[str]:
        """The first `limit` files of a full-text search (file namespace, title form).

        The caller owns the query's shape - `filetype:bitmap` and `intitle:` are CirrusSearch
        operators, not this method's business. An empty search is a valid answer: a term that
        matches nothing returns `[]`, and the cache says so (`hits: []`), so a resumed run does not
        ask again.
        """
        key = f"{term}\t{limit}"
        cached = self._load("search")
        entry = cached.get(key)
        if entry is None or entry["limit"] < limit:
            body = self.api(
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": term,
                    "srnamespace": "6",
                    "srlimit": limit,
                }
            )
            found = [
                canonical_file(h["title"]) for h in (body.get("query") or {}).get("search") or []
            ]
            entry = {"limit": limit, "files": found}
            cached[key] = entry
            self._save("search", cached)
        return list(entry["files"])[:limit]

    def geosearch(
        self, lat: float, lon: float, radius_m: int, limit: int
    ) -> list[tuple[str, float]]:
        """The Commons files geotagged within `radius_m` metres of a point, nearest first, as
        `(title form, distance in metres)`: `list=geosearch` in the file namespace. The API caps the
        radius at 10 km; a radius it refuses raises. An empty answer is a valid one and cached."""
        key = f"{lat:.6f}\t{lon:.6f}\t{radius_m}\t{limit}"
        cached = self._load("geosearch")
        entry = cached.get(key)
        if entry is None:
            body = self.api(
                {
                    "action": "query",
                    "list": "geosearch",
                    "gscoord": f"{lat}|{lon}",
                    "gsradius": radius_m,
                    "gslimit": limit,
                    "gsnamespace": "6",
                    "gsprimary": "all",
                }
            )
            hits = (body.get("query") or {}).get("geosearch") or []
            entry = [[canonical_file(h["title"]), float(h["dist"])] for h in hits]
            self._save("geosearch", {key: entry})
        return [(str(title), float(dist)) for title, dist in entry]

    def wikipedia_images(self, title: str, language: str = "en") -> dict[str, Any]:
        """A Wikipedia article's lead image and the files it shows, in page order:
        `{"missing": bool, "lead": title form | None, "files": [title form, ...]}`.

        `prop=pageimages` names the lead image and `prop=images` lists the article's file links
        (`imlimit=max`, at most 500: the search keeps the first dozen usable ones, so the rest is
        never read). A file that is not on Commons (a local `enwiki` upload) is named here all the
        same; the Commons `imageinfo` that follows reports it `missing`. A redirect is followed.
        `language` is the edition's code; an answer of another edition than the English one is
        cached under `<language>:<title>`, a form no article title has."""
        title = " ".join(title.split())
        key = title if language == "en" else f"{language}:{title}"
        cached = self._load("wikipedia_images")
        entry = cached.get(key)
        if entry is None:
            body = self.api(
                {
                    "action": "query",
                    "prop": "pageimages|images",
                    "piprop": "name",
                    "imlimit": "max",
                    "redirects": 1,
                    "titles": title,
                },
                url=WIKIPEDIA_API.format(language=language),
            )
            pages = (body.get("query") or {}).get("pages") or []
            if len(pages) != 1:
                raise CommonsError(f"Wikipedia answered {len(pages)} pages for {key!r}")
            page = pages[0]
            if page.get("missing") or page.get("invalid"):
                entry = {"missing": True, "lead": None, "files": []}
            else:
                lead = page.get("pageimage")
                entry = {
                    "missing": False,
                    "lead": canonical_file(lead) if lead else None,
                    # the edition names its file namespace in its own language (Datei:, Archivo:)
                    "files": [
                        canonical_file(i["title"].split(":", 1)[1])
                        for i in page.get("images") or []
                    ],
                }
            self._save("wikipedia_images", {key: entry})
        return dict(entry)

    def download(self, url: str) -> Path:
        """The bytes behind a URL, kept once under `files/<sha256 of the URL>`."""
        if not is_public_http_url(url):
            raise CommonsError(f"{url} is not a public http(s) URL - never fetched")
        target = self.cache / "files" / hashlib.sha256(url.encode("utf-8")).hexdigest()
        if not target.exists():
            body = self.get(url).content
            if not body:
                raise Unfetchable(f"{url} answered an empty body")
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(body)
            tmp.replace(target)
        return target
