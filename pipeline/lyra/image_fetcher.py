"""Federated search + download for probative images.

Fans out a single search query across the existing ConnectorRegistry imagery
and museums adapters, flattens the results into a uniform ImageCandidate type,
deduplicates by URL, caps per-source, and exposes a save-to-disk helper used
by the probative-images handler.

Verified against the actual codebase (2026-04-18):
- ConnectorRegistry.get_all() returns list[BaseConnector], not a dict.
  Individual lookup uses ConnectorRegistry.get(connector_id).
- connector.search() is an async method — no asyncio.to_thread needed.
- ContentItem uses `creator` (not `artist`) and `raw_data` (confirmed).
- Actual connector IDs: "wikimedia", "met_museum", "loc", "europeana",
  "getty_museum", "louvre", "pas".
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from pipeline.lyra.blocked_domains import is_public_http_url

logger = logging.getLogger(__name__)

# Hard cap on downloaded image bodies — connector URLs are remote-controlled
# data; without a cap a hostile/broken host can balloon disk and memory.
_MAX_IMAGE_BYTES = 25 * 1024 * 1024


# Wikimedia (upload.wikimedia.org and friends) rate-limits aggressive bot
# traffic with a 429 + 'Your bot is making too many requests' response.
# Theo's image-research stage runs many angles in parallel and previously
# fired dozens of concurrent downloads at Wikimedia, getting most rejected.
# We throttle to roughly 2 requests/second across the whole pipeline.
_WIKIMEDIA_RATE_LOCK = asyncio.Lock()
_WIKIMEDIA_MIN_INTERVAL_S = 0.5
_wikimedia_last_request_ts: float = 0.0


async def _throttle_wikimedia() -> None:
    """Enforce ~2 RPS across the whole process for upload.wikimedia.org."""
    global _wikimedia_last_request_ts
    async with _WIKIMEDIA_RATE_LOCK:
        now = time.monotonic()
        wait = _WIKIMEDIA_MIN_INTERVAL_S - (now - _wikimedia_last_request_ts)
        if wait > 0:
            await asyncio.sleep(wait)
        _wikimedia_last_request_ts = time.monotonic()


def _is_wikimedia_host(url: str) -> bool:
    return "wikimedia.org" in url or "wikipedia.org" in url


@dataclass
class ImageCandidate:
    url: str
    source: str  # connector id: "wikimedia", "met_museum", "loc", ...
    title: str
    description: str = ""
    artist: str = ""
    license: str = ""
    license_url: str = ""
    thumbnail_url: str = ""
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Serialize for storage in ResearchState.image_candidate_pool."""
        from dataclasses import asdict

        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> ImageCandidate:
        """Reconstruct from serialized form. Unknown keys ignored."""
        fields = {
            "url",
            "source",
            "title",
            "description",
            "artist",
            "license",
            "license_url",
            "thumbnail_url",
            "metadata",
        }
        return cls(**{k: v for k, v in d.items() if k in fields})

    @classmethod
    def from_probative_entry(cls, entry: dict) -> ImageCandidate:
        """Read a paper's stored probative_images entry for a banner or inline caption."""
        return cls(
            url=entry.get("source_url", "") or "",
            source=entry.get("source_name", "") or "",
            title=entry.get("title", "") or "",
            description=entry.get("description", "") or "",
            artist=entry.get("artist", "") or "",
            license=entry.get("license", "") or "",
            license_url=entry.get("license_url", "") or "",
        )


def deduplicate_candidates(cands: list[ImageCandidate]) -> list[ImageCandidate]:
    """Keep first occurrence per URL."""
    seen: set[str] = set()
    out: list[ImageCandidate] = []
    for c in cands:
        if c.url in seen:
            continue
        seen.add(c.url)
        out.append(c)
    return out


def select_top_per_connector(
    cands: list[ImageCandidate],
    per_source: int = 3,
) -> list[ImageCandidate]:
    """Cap the number of candidates returned per source, preserving input order."""
    counts: dict[str, int] = {}
    out: list[ImageCandidate] = []
    for c in cands:
        n = counts.get(c.source, 0)
        if n >= per_source:
            continue
        counts[c.source] = n + 1
        out.append(c)
    return out


# Verified connector IDs from pipeline/connectors/imagery/ and museums/.
# Only IDs that exist in the registry are listed here. Connectors flagged
# `available=False` (getty_museum, louvre, pas) are kept in the list so the
# registry's status check short-circuits them with a clear unavailable
# reason rather than silently hiding capabilities behind a missing ID.
_IMAGERY_CONNECTORS: tuple[str, ...] = (
    "wikimedia",
    "wikidata",
    "met_museum",
    "loc",
    "europeana",
    "getty_museum",
    "louvre",
    "pas",
)


def _item_to_candidate(item: object, connector_id: str) -> ImageCandidate:
    """Convert a ContentItem to an ImageCandidate.

    ContentItem fields (from pipeline/connectors/types.py):
      url, title, description, thumbnail_url, license, license_url,
      creator (not 'artist'), raw_data (dict | None).
    """
    raw = getattr(item, "raw_data", None) or {}
    return ImageCandidate(
        url=getattr(item, "url", "") or "",
        source=connector_id,
        title=getattr(item, "title", "") or "",
        description=getattr(item, "description", "") or "",
        # ContentItem uses 'creator', not 'artist'
        artist=getattr(item, "creator", "") or raw.get("artist", "") or "",
        license=getattr(item, "license", "") or "",
        license_url=getattr(item, "license_url", "") or "",
        thumbnail_url=getattr(item, "thumbnail_url", "") or getattr(item, "url", "") or "",
        metadata=raw,
    )


async def fetch_candidates(query: str, limit_per_source: int = 5) -> list[ImageCandidate]:
    """Fan out a query across all image-capable connectors in parallel.

    Returns deduplicated, source-capped candidates. Connectors that error out
    or return nothing are skipped silently so one misbehaving adapter can't
    block the whole pipeline.
    """
    from pipeline.connectors.registry import ConnectorRegistry

    async def _run_one(connector_id: str) -> list[ImageCandidate]:
        conn = ConnectorRegistry.get(connector_id)
        if conn is None:
            return []
        # Skip connectors flagged unavailable (e.g. Cloudflare-blocked or
        # API-deprecated) — calling .search() would still hit the dead/blocked
        # endpoint and log noise. The flag is the canonical source of truth.
        if not getattr(conn, "available", True):
            return []
        try:
            # search() is async — call it directly, no to_thread needed
            items = await conn.search(query=query, limit=limit_per_source)
        except Exception as exc:
            logger.info("connector %s failed for '%s': %s", connector_id, query, exc)
            return []
        return [_item_to_candidate(item, connector_id) for item in (items or [])]

    results = await asyncio.gather(*[_run_one(c) for c in _IMAGERY_CONNECTORS])
    flat: list[ImageCandidate] = []
    for batch in results:
        flat.extend(batch)
    deduped = deduplicate_candidates(flat)
    return select_top_per_connector(deduped, per_source=3)


async def download_candidate(cand: ImageCandidate, out_path: Path) -> bool:
    """Download the candidate's thumbnail (or full image) to disk.

    Returns True on success, False otherwise. Wikimedia hosts are throttled
    to stay within their bot policy and avoid 429s.
    """
    src = cand.thumbnail_url or cand.url
    if not src:
        return False

    # SSRF guard: connector results are remote-controlled data — reject
    # non-http(s) schemes and hosts resolving to private/loopback/link-local
    # IPs. The check does a blocking DNS lookup, so keep it off the loop.
    if not await asyncio.to_thread(is_public_http_url, src):
        logger.warning("rejected unsafe image url (non-http(s) or non-public host): %s", src)
        return False

    if _is_wikimedia_host(src):
        await _throttle_wikimedia()

    def _fetch() -> httpx.Response:
        return httpx.get(
            src,
            timeout=60.0,
            follow_redirects=True,
            headers={"User-Agent": "AncientNerdsResearch/1.0 (https://ancientnerds.com)"},
        )

    def _dl() -> None:
        resp = _fetch()
        if resp.status_code == 429:
            # Honor Retry-After (capped at 60s) and retry exactly once.
            try:
                delay = float(resp.headers.get("retry-after", ""))
            except ValueError:
                delay = 5.0
            time.sleep(min(max(delay, 0.0), 60.0))
            resp = _fetch()
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "")
        if not content_type.startswith("image/"):
            raise ValueError(f"not an image (content-type={content_type!r})")
        if len(resp.content) > _MAX_IMAGE_BYTES:
            raise ValueError(f"body of {len(resp.content)} bytes exceeds {_MAX_IMAGE_BYTES} cap")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(resp.content)

    try:
        await asyncio.to_thread(_dl)
        return True
    except Exception as exc:
        logger.warning("download failed %s: %s", src, exc)
        return False
