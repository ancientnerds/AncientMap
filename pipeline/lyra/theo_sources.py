"""Multi-source academic search for Theo's research pipeline.

Searches multiple academic and web APIs in parallel, deduplicates
results, and filters junk domains.  Each adapter creates its own
httpx.Client and handles errors independently.

Usage:
    from pipeline.lyra.theo_sources import MultiSourceSearch, RawSource

    searcher = MultiSourceSearch(settings)
    results = await searcher.search(queries=["Gobekli Tepe dating"], source_group="standard")
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

# Load .env so os.getenv() picks up THEO_* keys
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from pipeline.lyra.blocked_domains import listed_domain_of
from pipeline.lyra.config import LyraSettings
from pipeline.lyra.film_knowledge_rules import work_of
from pipeline.lyra.minimax_shared import (
    WebSearchResult,
    create_minimax_client,
    minimax_search,
)
from pipeline.lyra.site_search import search_sites
from pipeline.lyra.theo_citations import source_domain

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Timeout for all academic API calls (seconds)
# ---------------------------------------------------------------------------
_API_TIMEOUT = 10.0


def _server_asked_wait(resp: httpx.Response) -> float | None:
    """Seconds the server asked for before another attempt, or None.

    `Retry-After` is seconds by the standard. CORE sends its own
    `x-ratelimit-retry-after` as an ISO-8601 instant instead, which is more useful:
    it is the moment the sliding window has room again, so a saturated client stops
    guessing. Both are honoured; the exponential backoff is the last resort, for a
    server that says nothing.
    """
    seconds = resp.headers.get("retry-after")
    if seconds:
        try:
            return float(seconds)
        except ValueError:
            return None
    instant = resp.headers.get("x-ratelimit-retry-after")
    if instant:
        try:
            when = datetime.fromisoformat(instant.replace("Z", "+00:00"))
        except ValueError:
            return None
        return max(0.0, (when - datetime.now(when.tzinfo)).total_seconds())
    return None


def _retry_request(
    client: httpx.Client,
    method: str,
    url: str,
    max_retries: int = 3,
    **kwargs,
) -> httpx.Response:
    """Execute an HTTP request with exponential backoff on 429/5xx."""
    for attempt in range(max_retries + 1):
        resp = client.request(method, url, **kwargs)
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt < max_retries:
                wait = _server_asked_wait(resp) or float(2**attempt)
                logger.warning(
                    "Retrying %s %s (status %d, attempt %d, wait %ss)",
                    method,
                    url,
                    resp.status_code,
                    attempt + 1,
                    round(wait, 2),
                )
                time.sleep(wait)
                continue
        return resp
    return resp  # unreachable but satisfies type checker


class _PacedHost:
    """A process-wide minimum spacing between calls to one rate-limited host.

    CORE publishes its limit in the answer: `x-ratelimit-limit: 10` per second, with
    `x-ratelimit-remaining` counting down and `x-ratelimit-retry-after` naming the
    moment the window is free again. Measured 2026-10-04 21:16 UTC from inside the
    worker's own container with the production key: 200, so the limit is real and
    the credential is not the problem.

    The crawl asks for hundreds of queries at once, and every one of them became a
    429, three retries, then "CORE search failed" and a source missing from the
    dossier - which is a thinner dossier and a slower run, twice over. Staying
    under the published limit is cheaper than paying for the breach after the fact.

    One instance per process, shared by every adapter that talks to the host, and
    thread-safe: a research run dispatches searches through `asyncio.to_thread`, so
    the calls are concurrent threads, not coroutines.
    """

    def __init__(self, per_second: float) -> None:
        self._min_gap = 1.0 / per_second
        self._lock = threading.Lock()
        self._free_at = 0.0

    def wait(self) -> None:
        """Block until this call's slot is due. Sleeps outside the lock, so waiting
        for the next slot never blocks the calls that are already due."""
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._free_at)
            self._free_at = slot + self._min_gap
        delay = slot - now
        if delay > 0:
            time.sleep(delay)


# ---------------------------------------------------------------------------
# Domain blocklist — filter out social media and low-quality sources
# ---------------------------------------------------------------------------
BLOCKED_DOMAINS = frozenset(
    {
        # Social media
        "reddit.com",
        "old.reddit.com",
        "quora.com",
        "facebook.com",
        "m.facebook.com",
        "twitter.com",
        "x.com",
        "tiktok.com",
        "instagram.com",
        "pinterest.com",
        "youtube.com",
        "m.youtube.com",
        "linkedin.com",
        "medium.com",
        "tumblr.com",
        "4chan.org",
        # Tourism / e-commerce
        "tripadvisor.com",
        "yelp.com",
        "booking.com",
        "amazon.com",
        "ebay.com",
        "etsy.com",
        # Fringe / low-quality archaeology
        "gaia.com",
        "ancient-origins.net",
        "ancient-code.com",
    }
)

# ---------------------------------------------------------------------------
# Source group -> adapter name mapping
# ---------------------------------------------------------------------------
SOURCE_GROUPS: dict[str, list[str]] = {
    "minimal": ["ancientnerds_db", "semantic_scholar", "minimax"],
    "standard": [
        "ancientnerds_db",
        "ancientnerds_research",
        "film_facts",
        "youtube_transcripts",
        "semantic_scholar",
        "openalex",
        "crossref",
        "wikipedia",
        "minimax",
    ],
    "full": [
        "ancientnerds_db",
        "ancientnerds_research",
        "film_facts",
        "youtube_transcripts",
        "semantic_scholar",
        "openalex",
        "crossref",
        "core",
        "europeana",
        "smithsonian",
        "wikipedia",
        "nara",
        "minimax",
    ],
    "exhaustive": [
        "ancientnerds_db",
        "ancientnerds_research",
        "film_facts",
        "youtube_transcripts",
        "semantic_scholar",
        "openalex",
        "crossref",
        "core",
        "europeana",
        "smithsonian",
        "wikipedia",
        "internet_archive",
        "nara",
        "minimax",
    ],
}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class RawSource:
    """Unified source result from any search API."""

    url: str
    title: str
    snippet: str  # abstract or search snippet
    date: str = ""
    doi: str = ""  # Digital Object Identifier if available
    authors: list[str] = field(default_factory=list)
    venue: str = ""  # journal/conference name
    citation_count: int = 0
    source_api: str = ""  # which API found this (e.g., "semantic_scholar")
    default_tier: int = 0  # reliability: 1=academic, 2=reputable, 3=general, 4=context/self
    # Own prior papers (ancientnerds_research): context/pointer only, never
    # independent corroboration (spec 2026-08-04 §5).
    self_source: bool = False
    # Licence as reported by the adapter, when it knows one (OpenAlex OA
    # locations, Europeana rights). Empty otherwise — the training corpus
    # resolves the rest by domain and leaves genuinely unknown ones empty.
    license: str = ""
    # The query that surfaced this result. Filled by MultiSourceSearch, not by
    # the adapters: query -> source -> cited is retrieval training material.
    query: str = ""


# ---------------------------------------------------------------------------
# Abstract adapter
# ---------------------------------------------------------------------------


class SourceAdapter(ABC):
    """Abstract adapter for a search API."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    async def search(self, query: str, max_results: int = 10) -> list[RawSource]: ...

    @property
    @abstractmethod
    def default_tier(self) -> int: ...


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _reconstruct_abstract(inverted: dict) -> str:
    """Reconstruct abstract from OpenAlex inverted index format.

    OpenAlex stores abstracts as ``{"word": [positions]}``.
    """
    if not inverted:
        return ""
    words: dict[int, str] = {}
    for word, positions in inverted.items():
        for pos in positions:
            words[pos] = word
    return " ".join(words[i] for i in sorted(words))


def _strip_html(text: str) -> str:
    """Remove HTML tags from a string."""
    return re.sub(r"<[^>]+>", "", text)


def _request_error(exc: Exception) -> str:
    """Keep the HTTP status without logging a URL containing adapter credentials."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.RequestError):
        return type(exc).__name__
    return str(exc)


def _is_blocked(url: str) -> bool:
    """Check if a URL's domain is in the blocklist."""
    # Exact match and parent domain (e.g., "old.reddit.com" -> "reddit.com")
    return listed_domain_of(source_domain(url), BLOCKED_DOMAINS) is not None


# ---------------------------------------------------------------------------
# Adapter implementations
# ---------------------------------------------------------------------------


class SemanticScholarAdapter(SourceAdapter):
    """Semantic Scholar API — with API key and strict 1 req/sec rate limit.

    Rate limit: 1 request per second cumulative across all endpoints.
    We enforce this with a threading lock + timestamp tracking to ensure
    parallel query execution (via MultiSourceSearch) never exceeds the limit.
    """

    @property
    def name(self) -> str:
        return "semantic_scholar"

    @property
    def default_tier(self) -> int:
        return 1

    def __init__(self) -> None:
        import threading

        headers = {"Accept": "application/json"}
        api_key = os.getenv("THEO_SEMANTIC_SCHOLAR_KEY", "")
        if api_key:
            headers["x-api-key"] = api_key
        self._client = httpx.Client(
            base_url="https://api.semanticscholar.org/graph/v1",
            headers=headers,
            timeout=_API_TIMEOUT,
        )
        # Rate limiter: 1 request per second (strict, to avoid ban)
        self._rate_lock = threading.Lock()
        self._last_request_time = 0.0

    def _wait_for_rate_limit(self) -> None:
        """Ensure at least 1.1 seconds between requests (with margin).

        Claims a time slot under the lock, then sleeps outside it so
        other threads can claim their own slots without waiting for
        this thread's sleep to finish.
        """
        import time

        with self._rate_lock:
            now = time.monotonic()
            elapsed = now - self._last_request_time
            sleep_time = max(0.0, 1.1 - elapsed)
            self._last_request_time = now + sleep_time
        if sleep_time > 0:
            time.sleep(sleep_time)

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            import re
            import time

            # Semantic Scholar's bulk-search endpoint rejects queries with
            # trailing punctuation that survives URL-encoding — `"1200 BCE)?"`
            # (from a question's trailing parenthetical) becomes `%29%3F`
            # and the server returns 400 Bad Request. Strip everything that
            # isn't a word char, hyphen, or whitespace; collapse runs of
            # spaces; bail to empty results if the sanitiser eats it all.
            clean_query = re.sub(r"[^\w\s\-]", " ", query).strip()
            clean_query = re.sub(r"\s+", " ", clean_query)
            if not clean_query:
                return []

            # Bulk endpoint has no limit param — returns up to 1000, we slice
            _s2_params = {
                "query": clean_query,
                # NOTE: no "tldr" — the bulk endpoint rejects it with 400
                # "Unrecognized or unsupported fields" (verified 2026-07-31;
                # it silently killed EVERY S2 search). tldr was never parsed
                # downstream anyway.
                "fields": "title,abstract,publicationDate,publicationTypes,citationCount,influentialCitationCount,referenceCount,externalIds,openAccessPdf,venue,authors,fieldsOfStudy",
                "sort": "citationCount:desc",
                "publicationTypes": "JournalArticle,Review,Conference",
                "minCitationCount": "1",
                "fieldsOfStudy": "History,Art,Philosophy,Sociology,Geography,Environmental Science",
            }
            self._wait_for_rate_limit()
            resp = self._client.get("/paper/search/bulk", params=_s2_params)
            if resp.status_code == 429:
                logger.warning("Semantic Scholar rate limited — backing off 5s")
                time.sleep(5)
                self._wait_for_rate_limit()
                resp = self._client.get("/paper/search/bulk", params=_s2_params)
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            for paper in data.get("data", [])[:max_results]:
                doi = ""
                ext_ids = paper.get("externalIds") or {}
                if ext_ids.get("DOI"):
                    doi = ext_ids["DOI"]

                url = f"https://doi.org/{doi}" if doi else ""
                oa_pdf = paper.get("openAccessPdf") or {}
                if oa_pdf.get("url"):
                    url = oa_pdf["url"]
                elif not url:
                    paper_id = paper.get("paperId", "")
                    url = f"https://www.semanticscholar.org/paper/{paper_id}" if paper_id else ""

                if not url:
                    continue

                authors = [a.get("name", "") for a in (paper.get("authors") or []) if a.get("name")]

                # Use full publicationDate (YYYY-MM-DD) if available, else empty
                date = paper.get("publicationDate") or ""

                results.append(
                    RawSource(
                        url=url,
                        title=paper.get("title") or "",
                        snippet=paper.get("abstract") or "",
                        date=date,
                        doi=doi,
                        authors=authors,
                        venue=paper.get("venue") or "",
                        citation_count=paper.get("citationCount") or 0,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Semantic Scholar search failed for '%s': %s", query, exc)
            return []


class OpenAlexAdapter(SourceAdapter):
    """OpenAlex API — $1/day free with key, full-text search, sorted by impact.

    Follows the LLM quick reference at developers.openalex.org/guides/llm-quick-reference:
    - Uses api_key param (not just mailto) for $1/day free credit
    - Uses search= for full-text across title/abstract/fulltext
    - Sorts by cited_by_count:desc for highest-impact papers first
    - Filters out paratext (editorials, TOCs, etc.)
    - Exponential backoff on 429/500
    """

    @property
    def name(self) -> str:
        return "openalex"

    @property
    def default_tier(self) -> int:
        return 1

    def __init__(self) -> None:
        self._api_key = os.getenv("THEO_OPENALEX_KEY", "")
        self._email = os.getenv("THEO_OPENALEX_EMAIL", "")
        self._client = httpx.Client(
            base_url="https://api.openalex.org",
            headers={"Accept": "application/json"},
            timeout=30.0,  # OpenAlex recommends 30s timeout
        )

    def _request_with_retry(self, params: dict) -> dict:
        """GET /works with exponential backoff on 429/500/503.

        The final in-loop attempt raises via raise_for_status — no extra
        unconditional 5th request after the backoff attempts are spent.
        """
        import time as _time

        for attempt in range(4):  # initial + 3 retries
            resp = self._client.get("/works", params=params)
            if resp.status_code in (429, 500, 503) and attempt < 3:
                wait = 2**attempt  # 1, 2, 4 seconds
                logger.info("OpenAlex %d, retrying in %ds...", resp.status_code, wait)
                _time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError("unreachable: final OpenAlex attempt returns or raises")

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            # OpenAlex treats * and ? as wildcards, which the default stemmed
            # search rejects with 400 "Wildcards require exact search" —
            # question-shaped queries (trailing "?") failed entirely.
            # Verified live 2026-07-31: same query 400s with "?", 200 without.
            clean_query = query.replace("*", " ").replace("?", " ").strip()
            if not clean_query:
                return []
            params: dict[str, str] = {
                "search": clean_query,
                "filter": "type:!paratext",
                "select": "id,title,doi,publication_date,cited_by_count,authorships,primary_location,best_oa_location,abstract_inverted_index,open_access",
                "sort": "cited_by_count:desc",
                "per_page": str(min(max_results, 100)),
            }
            # api_key gives $1/day free; mailto gives polite pool only
            if self._api_key:
                params["api_key"] = self._api_key
            if self._email:
                params["mailto"] = self._email

            data = self._request_with_retry(params)

            results: list[RawSource] = []
            for work in data.get("results", []):
                doi = (work.get("doi") or "").removeprefix("https://doi.org/")

                # Prefer open access URL if available
                oa = work.get("open_access") or {}
                if oa.get("is_oa") and oa.get("oa_url"):
                    url = oa["oa_url"]
                else:
                    url = work.get("doi") or work.get("id") or ""
                if not url:
                    continue

                title = work.get("title") or ""
                snippet = _reconstruct_abstract(work.get("abstract_inverted_index") or {})
                date = work.get("publication_date") or ""

                authors = []
                for authorship in work.get("authorships") or []:
                    author_obj = authorship.get("author") or {}
                    aname = author_obj.get("display_name", "")
                    if aname:
                        authors.append(aname)

                venue = ""
                loc = work.get("primary_location") or {}
                source_obj = loc.get("source") or {}
                if source_obj.get("display_name"):
                    venue = source_obj["display_name"]

                # OpenAlex reports the licence on the location record. The open
                # access copy is the one we would ever archive, so it wins.
                oa_loc = work.get("best_oa_location") or {}
                license_name = oa_loc.get("license") or loc.get("license") or ""

                results.append(
                    RawSource(
                        url=url,
                        title=title,
                        snippet=snippet,
                        date=date,
                        doi=doi,
                        authors=authors,
                        venue=venue,
                        citation_count=work.get("cited_by_count") or 0,
                        source_api=self.name,
                        default_tier=self.default_tier,
                        license=license_name,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("OpenAlex search failed for '%s': %s", query, _request_error(exc))
            return []


class CrossrefAdapter(SourceAdapter):
    """Crossref API — free, polite pool via mailto."""

    @property
    def name(self) -> str:
        return "crossref"

    @property
    def default_tier(self) -> int:
        return 1

    def __init__(self) -> None:
        email = os.getenv("THEO_CROSSREF_EMAIL", "")
        headers: dict[str, str] = {"Accept": "application/json"}
        if email:
            headers["User-Agent"] = f"AncientMap/1.0 (mailto:{email})"
        self._client = httpx.Client(
            base_url="https://api.crossref.org",
            headers=headers,
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            resp = _retry_request(
                self._client,
                "GET",
                "/works",
                params={
                    "query": query,
                    "rows": str(max_results),
                    "select": "DOI,title,author,container-title,published,abstract,is-referenced-by-count",
                    "sort": "is-referenced-by-count",
                    "order": "desc",
                    "filter": "has-abstract:true",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            for item in data.get("message", {}).get("items", []):
                doi = item.get("DOI") or ""
                url = f"https://doi.org/{doi}" if doi else ""
                if not url:
                    continue

                titles = item.get("title") or []
                title = titles[0] if titles else ""

                abstract = _strip_html(item.get("abstract") or "")

                authors = []
                for author in item.get("author") or []:
                    parts = []
                    if author.get("given"):
                        parts.append(author["given"])
                    if author.get("family"):
                        parts.append(author["family"])
                    if parts:
                        authors.append(" ".join(parts))

                venue_list = item.get("container-title") or []
                venue = venue_list[0] if venue_list else ""

                date = ""
                published = item.get("published") or {}
                date_parts = published.get("date-parts") or []
                if date_parts and date_parts[0]:
                    date = "-".join(str(p) for p in date_parts[0])

                results.append(
                    RawSource(
                        url=url,
                        title=title,
                        snippet=abstract,
                        date=date,
                        doi=doi,
                        authors=authors,
                        venue=venue,
                        citation_count=item.get("is-referenced-by-count") or 0,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Crossref search failed for '%s': %s", query, exc)
            return []


#: 8 of the published 10 per second. The crawl bursts - hundreds of queries are
#: dispatched at once - and the last two slots of a limit are not worth a request
#: that costs three retries and then a source missing from the dossier.
_CORE_PACING = _PacedHost(8.0)


class CoreAdapter(SourceAdapter):
    """CORE API — requires API key."""

    @property
    def name(self) -> str:
        return "core"

    @property
    def default_tier(self) -> int:
        return 1

    def __init__(self, api_key: str) -> None:
        self._client = httpx.Client(
            base_url="https://api.core.ac.uk/v3",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            _CORE_PACING.wait()
            resp = _retry_request(
                self._client,
                "GET",
                "/search/works/",
                params={
                    "q": query,
                    "limit": str(max_results),
                    # CORE v3 has no sort parameter — returns by relevance
                },
            )
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            for item in data.get("results", []):
                url = item.get("downloadUrl") or ""
                if not url:
                    urls = item.get("sourceFulltextUrls") or []
                    url = urls[0] if urls else ""
                if not url:
                    continue

                authors = [a.get("name", "") for a in (item.get("authors") or []) if a.get("name")]

                # Extract date from yearPublished
                year = item.get("yearPublished")
                date = str(year) if year else ""

                # Extract venue from journals
                venue = ""
                journals = item.get("journals") or []
                if journals and isinstance(journals[0], dict):
                    venue = journals[0].get("title") or ""

                results.append(
                    RawSource(
                        url=url,
                        title=item.get("title") or "",
                        snippet=item.get("abstract") or "",
                        date=date,
                        doi=item.get("doi") or "",
                        authors=authors,
                        venue=venue,
                        citation_count=item.get("citationCount") or 0,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("CORE search failed for '%s': %s", query, exc)
            return []


class EuropeanaAdapter(SourceAdapter):
    """Europeana API — requires API key (wskey)."""

    @property
    def name(self) -> str:
        return "europeana"

    @property
    def default_tier(self) -> int:
        return 2

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client = httpx.Client(
            base_url="https://api.europeana.eu/record/v2",
            headers={"Accept": "application/json"},
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            resp = _retry_request(
                self._client,
                "GET",
                "/search.json",
                params={
                    "query": query,
                    "rows": str(max_results),
                    "wskey": self._api_key,
                    "profile": "rich",
                    "qf": "TYPE:TEXT",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            for item in data.get("items", []):
                url_list = item.get("edmIsShownAt") or []
                url = url_list[0] if url_list else ""
                if not url:
                    continue

                title_list = item.get("dcTitle") or item.get("title") or []
                if isinstance(title_list, dict):
                    title_list = list(title_list.values())
                    title_list = title_list[0] if title_list else []
                title = (
                    title_list[0]
                    if isinstance(title_list, list) and title_list
                    else str(title_list)
                    if title_list
                    else ""
                )

                desc_list = item.get("dcDescription") or []
                if isinstance(desc_list, dict):
                    desc_list = list(desc_list.values())
                    desc_list = desc_list[0] if desc_list else []
                snippet = (
                    desc_list[0]
                    if isinstance(desc_list, list) and desc_list
                    else str(desc_list)
                    if desc_list
                    else ""
                )

                date_list = item.get("dcDate") or []
                if isinstance(date_list, list) and date_list:
                    date = str(date_list[0])
                else:
                    date = str(date_list) if date_list else ""

                creators = item.get("dcCreator") or []
                if isinstance(creators, dict):
                    creators = list(creators.values())
                    creators = creators[0] if creators else []
                authors = (
                    list(creators)
                    if isinstance(creators, list)
                    else [str(creators)]
                    if creators
                    else []
                )

                venue_list = item.get("dataProvider") or []
                venue = (
                    venue_list[0]
                    if isinstance(venue_list, list) and venue_list
                    else str(venue_list)
                    if venue_list
                    else ""
                )

                # Europeana's rich profile carries per-item rights URLs
                # (rightsstatements.org / creativecommons.org).
                rights = item.get("rights") or []
                license_name = str(rights[0]) if isinstance(rights, list) and rights else ""

                results.append(
                    RawSource(
                        url=url,
                        title=title,
                        snippet=snippet,
                        date=date,
                        authors=authors,
                        venue=venue,
                        source_api=self.name,
                        default_tier=self.default_tier,
                        license=license_name,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Europeana search failed for '%s': %s", query, _request_error(exc))
            return []


class SmithsonianAdapter(SourceAdapter):
    """Smithsonian Open Access API — requires API key."""

    @property
    def name(self) -> str:
        return "smithsonian"

    @property
    def default_tier(self) -> int:
        return 2

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._client = httpx.Client(
            base_url="https://api.si.edu/openaccess/api/v1.0",
            headers={"Accept": "application/json"},
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            resp = _retry_request(
                self._client,
                "GET",
                "/search",
                params={
                    "q": query,
                    "rows": str(max_results),
                    "api_key": self._api_key,
                },
            )
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            for row in data.get("response", {}).get("rows", []):
                content = row.get("content") or {}
                desc_nr = content.get("descriptiveNonRepeating") or {}

                title = desc_nr.get("title")
                if isinstance(title, dict):
                    title = title.get("content")
                if not isinstance(title, str):
                    title = ""

                url = desc_nr.get("record_link") or ""
                if not url:
                    continue

                # Build snippet from freetext notes
                freetext = content.get("freetext") or {}
                notes = freetext.get("notes") or []
                snippet_parts = []
                for note in notes if isinstance(notes, list) else [notes]:
                    if isinstance(note, dict):
                        snippet_parts.append(note.get("content", ""))
                    elif isinstance(note, str):
                        snippet_parts.append(note)
                snippet = " ".join(snippet_parts)[:500]

                # Extract date from freetext.date
                date = ""
                date_entries = freetext.get("date") or []
                if isinstance(date_entries, list) and date_entries:
                    first_date = date_entries[0]
                    if isinstance(first_date, dict):
                        date = first_date.get("content", "")
                    elif isinstance(first_date, str):
                        date = first_date

                # Extract author from freetext.name
                authors: list[str] = []
                name_entries = freetext.get("name") or []
                if isinstance(name_entries, list) and name_entries:
                    first_name = name_entries[0]
                    if isinstance(first_name, dict):
                        author_name = first_name.get("content", "")
                    elif isinstance(first_name, str):
                        author_name = first_name
                    else:
                        author_name = ""
                    if author_name:
                        authors = [author_name]

                results.append(
                    RawSource(
                        url=url,
                        title=title,
                        snippet=snippet,
                        date=date,
                        authors=authors,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Smithsonian search failed for '%s': %s", query, _request_error(exc))
            return []


class WikipediaAdapter(SourceAdapter):
    """Wikipedia search API — no key needed."""

    @property
    def name(self) -> str:
        return "wikipedia"

    @property
    def default_tier(self) -> int:
        return 2

    def __init__(self) -> None:
        self._client = httpx.Client(
            base_url="https://en.wikipedia.org/w",
            headers={
                "Accept": "application/json",
                "User-Agent": "AncientNerdsTheo/1.0 (https://ancientnerds.com; research pipeline)",
            },
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 5) -> list[RawSource]:
        def _do() -> list[RawSource]:
            resp = self._client.get(
                "/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "srlimit": str(max_results),
                    "srnamespace": "0",
                    "srprop": "snippet|timestamp",
                    "srsort": "relevance",
                    "format": "json",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            search_hits = data.get("query", {}).get("search", [])
            if not search_hits:
                return []

            # Fetch lead-paragraph extracts in a single batched MediaWiki
            # query so the verifier sees ~500-char context instead of the
            # ~150-char search-result excerpt. Run #12 logged 10
            # Wikipedia-domain citations rejected with snippet_len<200 —
            # almost all of those were rejected as "snippet too short to
            # confirm the specific claim", not as topic mismatches. The
            # extract endpoint usually returns the article's intro, which
            # contains the date/place/agent that the verifier actually
            # needs to confirm a specific claim.
            titles = [h.get("title") or "" for h in search_hits if h.get("title")]
            extract_by_title: dict[str, str] = {}
            try:
                ex_resp = self._client.get(
                    "/api.php",
                    params={
                        "action": "query",
                        "prop": "extracts",
                        "exintro": "1",
                        "explaintext": "1",
                        "exlimit": "max",
                        "titles": "|".join(titles),
                        "format": "json",
                    },
                )
                ex_resp.raise_for_status()
                pages = (ex_resp.json().get("query") or {}).get("pages") or {}
                for page in pages.values():
                    t = page.get("title") or ""
                    text = (page.get("extract") or "").strip()
                    if t and text:
                        extract_by_title[t] = text
            except Exception as exc:
                # Don't fail the whole search if the extract batch hiccups —
                # fall back to the search-result snippet for every hit.
                logger.warning("Wikipedia extract batch failed: %s", exc)

            results: list[RawSource] = []
            for item in search_hits:
                title = item.get("title") or ""
                url = f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"
                raw_snippet = _strip_html(item.get("snippet") or "")
                extract = extract_by_title.get(title) or ""
                # Cap the extract at 2000 chars so we stay well under the
                # verifier's 3000-char window without truncating mid-sentence.
                snippet = (extract[:2000] or raw_snippet).strip()

                date = item.get("timestamp") or ""

                results.append(
                    RawSource(
                        url=url,
                        title=title,
                        snippet=snippet,
                        date=date,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Wikipedia search failed for '%s': %s", query, exc)
            return []


class InternetArchiveAdapter(SourceAdapter):
    """Internet Archive search API — no key needed."""

    @property
    def name(self) -> str:
        return "internet_archive"

    @property
    def default_tier(self) -> int:
        return 2

    def __init__(self) -> None:
        self._client = httpx.Client(
            base_url="https://archive.org",
            headers={"Accept": "application/json"},
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            resp = _retry_request(
                self._client,
                "GET",
                "/advancedsearch.php",
                params={
                    "q": query,
                    "output": "json",
                    "rows": str(max_results),
                    "fl[]": "identifier,title,description,date,creator,subject",
                    "sort[]": "downloads desc",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            for doc in data.get("response", {}).get("docs", []):
                identifier = doc.get("identifier") or ""
                if not identifier:
                    continue

                url = f"https://archive.org/details/{identifier}"
                title = doc.get("title") or ""
                snippet = doc.get("description") or ""
                if isinstance(snippet, list):
                    snippet = " ".join(snippet)

                # Fall back to subject if description is empty
                if not snippet:
                    subject = doc.get("subject") or ""
                    if isinstance(subject, list):
                        snippet = "; ".join(subject)
                    elif isinstance(subject, str):
                        snippet = subject

                date = doc.get("date") or ""

                creator = doc.get("creator") or []
                if isinstance(creator, str):
                    authors = [creator]
                elif isinstance(creator, list):
                    authors = list(creator)
                else:
                    authors = []

                results.append(
                    RawSource(
                        url=url,
                        title=title,
                        snippet=snippet[:500],
                        date=date,
                        authors=authors,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Internet Archive search failed for '%s': %s", query, exc)
            return []


class MiniMaxSearchAdapter(SourceAdapter):
    """MiniMax web search — reuses minimax_shared.py."""

    @property
    def name(self) -> str:
        return "minimax"

    @property
    def default_tier(self) -> int:
        return 3

    def __init__(self, settings: LyraSettings) -> None:
        self._client = create_minimax_client(
            settings.minimax_base_url,
            settings.minimax_api_key,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            ws_results: list[WebSearchResult] = minimax_search(self._client, query)
            return [
                RawSource(
                    url=r.url,
                    title=r.title,
                    snippet=r.snippet,
                    date=r.date,
                    source_api=self.name,
                    default_tier=self.default_tier,
                )
                for r in ws_results[:max_results]
                if r.url
            ]

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("MiniMax search failed for '%s': %s", query, exc)
            return []


# ---------------------------------------------------------------------------
# Internal database adapter — search our own unified_sites
# ---------------------------------------------------------------------------


class UnifiedSitesAdapter(SourceAdapter):
    """Search the AncientNerds unified_sites database for matching sites.

    Reuses the same search_sites() function that Lyra chat uses — same
    ILIKE matching, source priority ordering, and deduplication.
    """

    @property
    def name(self) -> str:
        return "ancientnerds_db"

    @property
    def default_tier(self) -> int:
        return 1  # Our own curated data

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            # pipeline.lyra.site_search, not the api LangChain @tool: the Lyra
            # image has no api package, so the old import failed on every query
            # and this tier-1 source was silently missing from every journal.
            sites = search_sites(query, limit=min(max_results, 25))
            results: list[RawSource] = []
            for site in sites:
                snippet_parts = []
                if site.get("description"):
                    snippet_parts.append(site["description"])
                if site.get("period"):
                    snippet_parts.append(f"Period: {site['period']}")
                if site.get("country"):
                    snippet_parts.append(f"Country: {site['country']}")
                if site.get("type"):
                    snippet_parts.append(f"Type: {site['type']}")
                snippet = ". ".join(snippet_parts)

                url = f"https://ancientnerds.com/?site={site['name'].replace(' ', '+')}"

                results.append(
                    RawSource(
                        url=url,
                        title=f"{site['name']} (AncientNerds Database)",
                        snippet=snippet,
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("UnifiedSites DB search failed for '%s': %s", query, exc)
            return []


class PublicResearchAdapter(SourceAdapter):
    """Search published Theo research papers in Qdrant for citation use.

    Finds relevant sections from public papers and returns them as sources
    that specialists can cite. Same Qdrant collection used for duplicate
    detection and future Lyra RAG.
    """

    @property
    def name(self) -> str:
        return "ancientnerds_research"

    @property
    def default_tier(self) -> int:
        return 4  # Context tier — own papers are leads, not evidence (2026-08-04)

    async def search(self, query: str, max_results: int = 3) -> list[RawSource]:
        def _do() -> list[RawSource]:
            from pipeline.lyra.theo_research_index import search_sections

            hits = search_sections(query, limit=min(max_results, 3))
            results: list[RawSource] = []
            for hit in hits:
                url = f"https://ancientnerds.com/theo/public/{hit['paper_slug']}"
                results.append(
                    RawSource(
                        url=url,
                        title=f"[self] {hit['paper_title']} — {hit['section_title']} (AncientNerds Research)",
                        snippet=hit["section_text"][:500],
                        source_api=self.name,
                        default_tier=self.default_tier,
                        self_source=True,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("PublicResearch search failed for '%s': %s", query, exc)
            return []


class TranscriptAdapter(SourceAdapter):
    """Search YouTube video transcripts in Qdrant for citation use.

    Searches the existing `transcripts` Qdrant collection (populated by both
    the Lyra news pipeline and user-provided videos in Theo). Returns
    timestamped YouTube deep links as citations.

    Reuses _hybrid_search() from lyra_tools.py — no duplicate search code.
    """

    @property
    def name(self) -> str:
        return "youtube_transcripts"

    @property
    def default_tier(self) -> int:
        return 3  # User-generated content (YouTube)

    async def search(self, query: str, max_results: int = 5) -> list[RawSource]:
        def _do() -> list[RawSource]:
            from api.services.lyra_tools import HybridSearchUnavailableError, _hybrid_search

            try:
                items, _ = _hybrid_search(query, collection="transcripts", limit=max_results)
            except HybridSearchUnavailableError as exc:
                # One adapter of many — a Qdrant outage must not kill the
                # whole research run, but it must be visible (P2-12,
                # audit 2026-08-05).
                logger.warning("youtube_transcripts adapter degraded, Qdrant down: %s", exc)
                return []

            results: list[RawSource] = []
            seen_videos: set[str] = set()
            for item in items:
                vid = item.get("video_id", "")
                if not vid or vid in seen_videos:
                    continue
                seen_videos.add(vid)

                start = item.get("start_seconds", 0)
                end = item.get("end_seconds", 0)
                title = item.get("video_title", "")
                channel = item.get("channel", "")
                text = item.get("text_preview", "")
                published = item.get("published_at", "")

                # Format timestamp as MM:SS
                def _fmt(s: int) -> str:
                    return f"{s // 60}:{s % 60:02d}"

                ts_label = f"[{_fmt(start)}-{_fmt(end)}]" if end > start else f"[{_fmt(start)}]"
                source_label = f" — {channel}" if channel else ""

                url = f"https://youtu.be/{vid}?t={start}"
                results.append(
                    RawSource(
                        url=url,
                        title=f"{title} {ts_label}{source_label} (YouTube)",
                        snippet=text[:500],
                        date=published[:10] if published else "",
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Transcript search failed for '%s': %s", query, exc)
            return []


#: The quoted words of one work in a film's result. Fewer than what counts as a fetched page
#: (handlers/content_fetch.py), so the page itself is still read.
_QUOTED_WORDS = 450


def _one_of_two(first: RawSource, second: RawSource) -> RawSource:
    """Two results with one address. A film's result has only the address, a name and a few words,
    so a catalogue's result with DOI, authors and abstract is the better one. Two films' results
    keep the words of both."""
    films = [r.source_api == "film_facts" for r in (first, second)]
    if films == [True, False]:
        return second
    joined = f"{first.snippet} … {second.snippet}"
    if films == [True, True] and second.snippet not in first.snippet:
        if len(joined) <= _QUOTED_WORDS:
            first.snippet = joined
    return first


class FilmFactsAdapter(SourceAdapter):
    """The original works behind the checked facts of our films (docs/procedures/FILM_KNOWLEDGE.md).

    It returns the work, never us: its address, its name and its own words. Our statement helps to
    find the row and stays out of the result, because a snippet is archived as the source's text and
    citations are checked against it. For the same reason a row is left out when it has no quotation,
    or when nobody can say which of its addresses the quotations come from. One row is one source:
    a copy or another page of the same work is no second witness.
    """

    @property
    def name(self) -> str:
        return "film_facts"

    @property
    def default_tier(self) -> int:
        return 3  # The registry scores the work itself by its address

    async def search(self, query: str, max_results: int = 5) -> list[RawSource]:
        def _do() -> list[RawSource]:
            from api.services.lyra_tools import (
                FILM_FACT_MIN_RELEVANCE,
                HybridSearchUnavailableError,
                _hybrid_search,
            )

            try:
                items, _ = _hybrid_search(query, collection="film_facts", limit=max_results)
            except HybridSearchUnavailableError as exc:
                logger.warning("film_facts adapter degraded, Qdrant down: %s", exc)
                return []

            works: dict[str, RawSource] = {}
            for item in items:
                words, url = item["text_preview"], item["quoted_at"]
                if item["relevance"] < FILM_FACT_MIN_RELEVANCE or not words or not url:
                    continue
                found = RawSource(
                    url=url,
                    title=work_of(item["source"]),
                    snippet=words[:_QUOTED_WORDS],
                    source_api=self.name,
                    default_tier=self.default_tier,
                )
                works[url] = _one_of_two(works[url], found) if url in works else found
            return list(works.values())

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("Film fact search failed for '%s': %s", query, exc)
            return []


class NaraAdapter(SourceAdapter):
    """U.S. National Archives Catalog API v2 — requires API key.

    Declassified/archival primary-source government records. Only searches
    `availableOnline=true` records so every hit links to an actual scan, not
    just finding-aid metadata.

    Quota: 10,000 calls/month. `_retry_request`'s exponential backoff only
    retries transient 429/5xx errors — it is NOT a quota guard, and does
    nothing to bound total call volume. The real budget comes from group
    membership: nara is `full`/`exhaustive`-only (removed from `standard`,
    2026-08-05 review), so it's only called when THEO_SOURCE_APIS is one of
    those (prod sets `full`). Worst case per paper: max_angles(12) *
    max_search_rounds_per_angle(4) * queries_per_angle(5) = 240 calls —
    leaves ~41 papers/month of headroom before the 10k ceiling if run
    back-to-back at full/exhaustive.
    """

    @property
    def name(self) -> str:
        return "nara"

    @property
    def default_tier(self) -> int:
        return 1  # Primary sources — declassified/archival government records outrank secondary literature

    def __init__(self, api_key: str) -> None:
        self._client = httpx.Client(
            base_url="https://catalog.archives.gov/api/v2",
            headers={"x-api-key": api_key, "Accept": "application/json"},
            timeout=_API_TIMEOUT,
        )

    async def search(self, query: str, max_results: int = 10) -> list[RawSource]:
        def _do() -> list[RawSource]:
            resp = _retry_request(
                self._client,
                "GET",
                "/records/search",
                params={
                    "q": query,
                    "limit": str(max_results),
                    "availableOnline": "true",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            results: list[RawSource] = []
            hits = data.get("body", {}).get("hits", {}).get("hits", [])
            for hit in hits:
                record = hit.get("_source", {}).get("record") or {}
                na_id = record.get("naId")
                if not na_id:
                    continue

                snippet = (record.get("scopeAndContentNote") or "")[:500]
                if not snippet:
                    level = record.get("levelOfDescription") or ""
                    types = record.get("generalRecordsTypes") or []
                    snippet = ", ".join(part for part in [level, *types] if part)

                date = ""
                production_dates = record.get("productionDates") or []
                if production_dates and isinstance(production_dates[0], dict):
                    year = production_dates[0].get("year")
                    date = str(year) if year else ""

                results.append(
                    RawSource(
                        url=f"https://catalog.archives.gov/id/{na_id}",
                        title=record.get("title") or "",
                        snippet=snippet,
                        date=date,
                        venue="U.S. National Archives",
                        source_api=self.name,
                        default_tier=self.default_tier,
                    )
                )
            return results

        try:
            return await asyncio.to_thread(_do)
        except Exception as exc:
            logger.warning("NARA search failed for '%s': %s", query, exc)
            return []


# ---------------------------------------------------------------------------
# Unpaywall enricher (post-search, not a search adapter)
# ---------------------------------------------------------------------------


async def enrich_with_unpaywall(sources: list[RawSource]) -> None:
    """For sources with a DOI, check Unpaywall for free PDF availability.

    Modifies sources in-place: sets url to the OA PDF if found and the
    current url is just a doi.org redirect.
    """
    email = os.getenv("THEO_UNPAYWALL_EMAIL", "")
    doi_sources = [s for s in sources if s.doi]
    if not email or not doi_sources:
        return

    client = httpx.Client(
        base_url="https://api.unpaywall.org/v2",
        headers={"Accept": "application/json"},
        timeout=_API_TIMEOUT,
    )

    def _enrich_one(source: RawSource) -> None:
        try:
            resp = client.get(f"/{source.doi}", params={"email": email})
            resp.raise_for_status()
            data = resp.json()
            best_oa = data.get("best_oa_location") or {}
            oa_url = best_oa.get("url_for_pdf") or best_oa.get("url") or ""
            if oa_url and source.url.startswith("https://doi.org/") and not _is_blocked(oa_url):
                source.url = oa_url
        except Exception as exc:
            logger.debug("Unpaywall lookup failed for DOI %s: %s", source.doi, _request_error(exc))

    try:
        await asyncio.gather(*[asyncio.to_thread(_enrich_one, s) for s in doi_sources])
    except Exception as exc:
        logger.warning("Unpaywall enrichment failed: %s", exc)
    finally:
        client.close()


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


class MultiSourceSearch:
    """Orchestrates parallel searches across multiple APIs."""

    def __init__(self, settings: LyraSettings) -> None:
        self._settings = settings
        self._adapters: dict[str, SourceAdapter] = {}
        self._init_adapters()

    def _init_adapters(self) -> None:
        """Initialize all available adapters based on which API keys are set."""
        # Always available (no key required, or key is optional)
        self._adapters["ancientnerds_db"] = UnifiedSitesAdapter()
        # youtube_transcripts and film_facts reuse api.services.lyra_tools._hybrid_search and
        # ancientnerds_research reaches Qdrant through api.services.lyra_embeddings,
        # so all three need the api package (plus its Qdrant/Voyage stack). Dockerfile.lyra
        # copies pipeline/ only, so inside the lyra container those imports raise
        # ModuleNotFoundError on EVERY query — the adapters logged a warning per
        # research cluster and contributed nothing (246 warnings in the 2026-09-14
        # run alone). Register them only where they can actually run. find_spec("api")
        # locates the package without executing api/__init__.py, which would pull in
        # the whole FastAPI app; probing a submodule instead would import that parent.
        if importlib.util.find_spec("api") is not None:
            self._adapters["ancientnerds_research"] = PublicResearchAdapter()
            self._adapters["youtube_transcripts"] = TranscriptAdapter()
            self._adapters["film_facts"] = FilmFactsAdapter()
        else:
            logger.info(
                "ancientnerds_research, youtube_transcripts and film_facts adapters unavailable: "
                "the api package is not part of this image (lyra ships pipeline/ only)"
            )
        self._adapters["semantic_scholar"] = SemanticScholarAdapter()
        self._adapters["openalex"] = OpenAlexAdapter()
        self._adapters["crossref"] = CrossrefAdapter()
        self._adapters["wikipedia"] = WikipediaAdapter()
        self._adapters["internet_archive"] = InternetArchiveAdapter()

        # MiniMax — requires key from LyraSettings
        if self._settings.minimax_api_key:
            self._adapters["minimax"] = MiniMaxSearchAdapter(self._settings)

        # Key-gated adapters
        core_key = os.getenv("THEO_CORE_KEY", "")
        if core_key:
            self._adapters["core"] = CoreAdapter(core_key)

        europeana_key = os.getenv("THEO_EUROPEANA_KEY", "")
        if europeana_key:
            self._adapters["europeana"] = EuropeanaAdapter(europeana_key)

        smithsonian_key = os.getenv("THEO_SMITHSONIAN_KEY", "")
        if smithsonian_key:
            self._adapters["smithsonian"] = SmithsonianAdapter(smithsonian_key)

        nara_key = os.getenv("NARA_API_KEY", "")
        if nara_key:
            self._adapters["nara"] = NaraAdapter(nara_key)

        available = list(self._adapters.keys())
        logger.info("MultiSourceSearch initialized with %d adapters: %s", len(available), available)

    async def search(
        self,
        queries: list[str],
        source_group: str,
        disabled_adapters: list[str] | None = None,
    ) -> list[RawSource]:
        """Run searches across APIs appropriate for the source_group.

        source_group values:
        - "minimal": AncientNerds DB + Semantic Scholar + MiniMax
        - "standard": + OpenAlex + Wikipedia + Crossref
        - "full": + CORE + Europeana + Smithsonian + NARA
        - "exhaustive": all sources + Internet Archive + Unpaywall enrichment

        Returns deduplicated list of RawSource, sorted by default_tier then citation_count.
        """
        # 1. Determine which adapters to use
        skip = set(disabled_adapters or [])
        wanted_names = SOURCE_GROUPS.get(source_group, SOURCE_GROUPS["minimal"])
        active_adapters = [
            self._adapters[name]
            for name in wanted_names
            if name in self._adapters and name not in skip
        ]

        if not active_adapters:
            logger.warning("No adapters available for source_group '%s'", source_group)
            return []

        # 2. For each query, run all selected adapters in parallel
        all_tasks = []
        task_queries: list[str] = []
        for query in queries:
            for adapter in active_adapters:
                all_tasks.append(adapter.search(query))
                task_queries.append(query)

        all_results: list[list[RawSource]] = await asyncio.gather(*all_tasks)

        # 3. Flatten, tagging each result with the query that produced it.
        # gather preserves task order, so task_queries lines up positionally.
        flat: list[RawSource] = []
        for query, result_list in zip(task_queries, all_results, strict=True):
            for r in result_list:
                if not r.query:
                    r.query = query
                flat.append(r)

        # 4. Filter blocked domains
        filtered = [r for r in flat if not _is_blocked(r.url)]

        # 5. Deduplicate by URL (keep first seen, but never a film's poorer result)
        by_url: dict[str, RawSource] = {}
        for r in filtered:
            normalized_url = r.url.rstrip("/")
            known = by_url.get(normalized_url)
            by_url[normalized_url] = r if known is None else _one_of_two(known, r)
        url_deduped = list(by_url.values())

        # 6. Deduplicate by DOI (prefer higher-tier source)
        doi_best: dict[str, RawSource] = {}
        no_doi: list[RawSource] = []
        for r in url_deduped:
            if r.doi:
                doi_lower = r.doi.lower()
                existing = doi_best.get(doi_lower)
                if existing is None:
                    doi_best[doi_lower] = r
                elif r.default_tier < existing.default_tier:
                    # Lower tier number = higher quality
                    doi_best[doi_lower] = r
                elif (
                    r.default_tier == existing.default_tier
                    and r.citation_count > existing.citation_count
                ):
                    doi_best[doi_lower] = r
            else:
                no_doi.append(r)

        deduped = list(doi_best.values()) + no_doi

        # 7. Unpaywall enrichment for exhaustive searches
        if source_group == "exhaustive":
            await enrich_with_unpaywall(deduped)

        # 8. Sort: tier 1 first, ..., tier 4 (own papers / context) last.
        #    Within each tier, sort by citation_count descending.
        deduped.sort(key=lambda r: (r.default_tier, -r.citation_count))

        logger.info(
            "MultiSourceSearch: %d queries x %d adapters -> %d raw -> %d after dedup (group=%s)",
            len(queries),
            len(active_adapters),
            len(flat),
            len(deduped),
            source_group,
        )

        return deduped
