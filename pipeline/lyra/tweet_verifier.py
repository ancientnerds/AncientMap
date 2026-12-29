"""Fact verification for generated posts using an LLM."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.database import NewsItem, NewsVideo, get_session
from pipeline.lyra.config import (
    _MINIMAX_ADAPTIVE_MAX_TOKENS_FLOOR,
    LyraAPIError,
    LyraSettings,
    _get_settings,
    call_api,
    has_llm_key,
)
from pipeline.lyra.minimax_shared import parse_fenced_json
from pipeline.lyra.story_language import story_script_bleed
from pipeline.lyra.transcript_fetcher import extract_transcript_segment, parse_timestamp_to_seconds

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "verify_tweets.txt"
WEB_VERIFY_PROMPT_PATH = Path(__file__).parent / "prompts" / "story_web_verify.txt"

_DESC_EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "names": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Correct spellings of site names, researcher names, culture names",
        },
        "source_urls": {
            "type": "array",
            "items": {"type": "string"},
            "description": "URLs to papers, articles, or references about the topic (not social media, merch, courses)",
        },
    },
    "required": ["names", "source_urls"],
    "additionalProperties": False,
}


def _extract_from_description(
    description: str, headline: str, settings: LyraSettings
) -> tuple[list[str], list[str]]:
    """Use LLM to extract correct names and source URLs from a YouTube description.

    Returns (names, source_urls).
    """
    try:
        response = call_api(
            model=settings.model_relevance,
            max_tokens=1024,
            temperature=0.0,
            system=(
                "Extract from this YouTube video description:\n"
                "1. Correct spellings of archaeological site names, researcher names, and culture names\n"
                "2. URLs that link to papers, news articles, or academic sources about the topic\n\n"
                "IGNORE: social media links, merch/shop links, course links, Patreon, "
                "subscribe prompts, affiliate links, hashtags, timestamps.\n"
                "Only extract names and URLs relevant to archaeology/history content."
            ),
            messages=[
                {
                    "role": "user",
                    "content": f"Topic: {headline}\n\nDescription:\n{description[:1500]}",
                }
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "DescriptionExtract",
                    "strict": True,
                    "schema": _DESC_EXTRACT_SCHEMA,
                },
            },
        )
    except LyraAPIError as exc:
        logger.warning("Description extraction failed for %r: %s", headline[:80], exc)
        return [], []

    text = response.text
    if not text:
        return [], []
    try:
        data = json.loads(text)
        # Double-encoded string fallback
        if isinstance(data.get("names"), str):
            data["names"] = json.loads(data["names"])
        if isinstance(data.get("source_urls"), str):
            data["source_urls"] = json.loads(data["source_urls"])
        return data.get("names", []), data.get("source_urls", [])
    except (json.JSONDecodeError, ValueError):
        return [], []


_MODEL_VERDICTS = ["VERIFY_AS_IS", "MODIFY", "REJECT"]

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "verification_level": {"type": "string", "enum": _MODEL_VERDICTS},
        "timestamp": {"type": "string"},
        "suggested_modification": {
            "anyOf": [
                {
                    "type": "object",
                    "properties": {
                        "modified_text": {"type": "string"},
                        "changes_explained": {"type": "string"},
                    },
                    "required": ["modified_text", "changes_explained"],
                    "additionalProperties": False,
                },
                {"type": "null"},
            ],
        },
    },
    "required": ["verification_level", "timestamp", "suggested_modification"],
    "additionalProperties": False,
}


def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def verify_single_post(
    item: NewsItem,
    transcript_text: str,
    model: str,
    system_prompt: str | None = None,
    max_tokens: int | None = None,
    video_title: str | None = None,
    video_tags: list[str] | None = None,
    desc_names: list[str] | None = None,
) -> dict | None:
    """Verify a single post against the transcript.

    Returns verification result dict or None on failure.
    """
    if not item.post_text:
        return {"verification_level": "SKIP", "reason": "no_post_text"}

    # Extract transcript around the timestamp, fall back to start of transcript
    if item.timestamp_range:
        segment = extract_transcript_segment(transcript_text, item.timestamp_range)
    else:
        segment = None
    if not segment and transcript_text:
        segment = transcript_text[:3000]
    if not segment:
        logger.warning(f"Item {item.id}: no transcript segment, marking as unverifiable")
        return {"verification_level": "SKIP", "reason": "no_transcript_segment"}

    if system_prompt is None:
        system_prompt = _load_prompt()

    # Build context with video metadata for proper noun checking
    metadata_lines = []
    if video_title:
        metadata_lines.append(f"Video title: {video_title}")
    if video_tags:
        metadata_lines.append(f"Video tags: {', '.join(t for t in video_tags if t)}")
    if desc_names:
        metadata_lines.append(f"Correct names from description: {', '.join(desc_names)}")
    metadata_block = "\n".join(metadata_lines)

    ts_label = item.timestamp_range or "start of video"
    user_content = (
        f"Tweet to verify:\n{item.post_text}\n\n"
        f"{metadata_block}\n\n"
        f"Relevant transcript segment (roughly from {ts_label}):\n"
        f"<transcript_segment>\n{segment}\n</transcript_segment>"
    )

    try:
        _max_tokens = max_tokens if max_tokens is not None else _get_settings().max_tokens
        response = call_api(
            model=model,
            max_tokens=_max_tokens,
            thinking={"type": "adaptive"},
            system=system_prompt,
            messages=[{"role": "user", "content": user_content}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "FactVerification",
                    "strict": True,
                    "schema": VERIFY_SCHEMA,
                },
            },
        )
    except LyraAPIError as e:
        logger.warning(f"Verification API error for item {item.id}: {e}")
        return None

    text_block = response.text or None
    if not text_block:
        logger.warning(f"Empty verification response for item {item.id}")
        return None
    try:
        result = json.loads(text_block)
    except ValueError:
        logger.warning("Failed to parse verification result for item %s", item.id)
        return None
    # SKIP is a local checkpoint for missing input. The model cannot issue it.
    if not isinstance(result, dict) or result.get("verification_level") not in _MODEL_VERDICTS:
        logger.warning("Invalid verification result for item %s", item.id)
        return None
    if result["verification_level"] == "MODIFY":
        mod = result.get("suggested_modification")
        text = mod.get("modified_text") if isinstance(mod, dict) else None
        if not isinstance(text, str) or not text.strip():
            logger.warning("Missing verifier rewrite for item %s", item.id)
            return None
    return result


def verify_video_posts(
    video: NewsVideo,
    settings: LyraSettings,
    system_prompt: str | None = None,
) -> int:
    """Verify all posts for a video against its transcript.

    Applies modifications or clears rejected posts.
    Returns number of items verified.
    """
    if not video.transcript_text:
        return 0

    if not has_llm_key(settings):
        logger.error("No LLM API key configured")
        return 0
    if system_prompt is None:
        system_prompt = _load_prompt()

    with get_session() as session:
        items = (
            session.query(NewsItem)
            .filter(
                NewsItem.video_id == video.id,
                NewsItem.post_text.isnot(None),
                NewsItem.verified_at.is_(None),
            )
            .all()
        )

        if not items:
            # All items already verified — transition the video if needed
            v = session.get(NewsVideo, video.id)
            if v and v.status == "posted":
                v.status = "verified"
                logger.info(
                    f"Video {video.id}: all items already verified, transitioning to 'verified'"
                )
            return 0

        # Extract names + source URLs from description once per video
        desc_names: list[str] = []
        desc_source_urls: list[str] = []
        if video.description:
            desc_names, desc_source_urls = _extract_from_description(
                video.description, video.title or "", settings
            )

        verified = 0
        skipped = 0
        for item in items:
            # verified_at is the processing checkpoint, including SKIP and REJECT.
            # A public Radar citation also needs a positive transcript verdict.
            item.radar_verified = False
            result = verify_single_post(
                item,
                video.transcript_text,
                settings.model_verify,
                system_prompt,
                max_tokens=settings.max_tokens,
                video_title=video.title,
                video_tags=video.tags,
                desc_names=desc_names,
            )
            if not result:
                skipped += 1
                continue

            level = result.get("verification_level", "")

            if level == "SKIP":
                # Deterministic failure — mark verified to prevent infinite retry
                item.verified_at = datetime.now(UTC)
                logger.info(f"Auto-verified item {item.id}: {result.get('reason', 'unverifiable')}")
                verified += 1
                continue

            if level == "REJECT":
                item.news_category = "unverified"
                item.significance = 1
                logger.info(f"Unverified item {item.id} (claims not supported by transcript)")
            elif level == "MODIFY":
                mod = result.get("suggested_modification", {})
                modified = mod.get("modified_text", "") if mod else ""
                bleed = story_script_bleed(texts=[modified])
                if bleed:
                    # A rewrite that brings foreign script in is an unusable
                    # verifier answer: not applied, item stays unverified and
                    # is verified again next cycle (same as an unparsable one).
                    logger.warning(
                        f"Verifier rewrite with foreign script for item {item.id}: "
                        f"{bleed[:3]!r}, not applied"
                    )
                    skipped += 1
                    continue
                if modified:
                    # Extract name corrections by comparing old and new text
                    # Apply them to headline, facts, and summary too
                    old_text = item.post_text or ""
                    item.post_text = modified

                    # Find words that changed between old and new post_text
                    old_words = set(old_text.split())
                    new_words = set(modified.split())
                    # Look for capitalized words that appeared in new but not old
                    for new_w in new_words - old_words:
                        if not new_w[0].isupper() or len(new_w) < 3:
                            continue
                        # Find the old word it likely replaced (same prefix)
                        for old_w in old_words - new_words:
                            if not old_w[0].isupper() or len(old_w) < 3:
                                continue
                            # Simple heuristic: first 3 chars match = likely same name
                            if old_w[:3].lower() == new_w[:3].lower() and old_w != new_w:
                                if item.headline:
                                    item.headline = item.headline.replace(old_w, new_w)
                                if item.summary:
                                    item.summary = item.summary.replace(old_w, new_w)
                                if item.facts:
                                    item.facts = [
                                        f.replace(old_w, new_w) if isinstance(f, str) else f
                                        for f in item.facts
                                    ]
                                logger.info(f"Name fix in item {item.id}: {old_w} -> {new_w}")

                    logger.info(
                        f"Modified post for item {item.id}: {mod.get('changes_explained', '')}"
                    )

            elif level != "VERIFY_AS_IS":
                skipped += 1
                continue

            item.radar_verified = level == "VERIFY_AS_IS" or (
                level == "MODIFY" and bool(modified.strip())
            )
            # Never overwrite an original timestamp, including the first second.
            ts = result.get("timestamp")
            if ts and item.radar_verified and item.timestamp_seconds is None:
                secs = parse_timestamp_to_seconds(ts)
                if secs is not None:
                    item.timestamp_seconds = secs

            # Save description source URLs (filtered + deduped + validated)
            if desc_source_urls:
                from urllib.parse import urlparse

                import httpx

                from pipeline.lyra.blocked_domains import BLOCKED_DOMAINS, is_public_http_url

                # Fresh list, NOT the tracked JSONB value — mutating the same
                # object in place and reassigning it is invisible to
                # SQLAlchemy's change detection (lost update on web_sources).
                existing = list(item.web_sources or [])
                seen = {s["url"] for s in existing if isinstance(s, dict)}
                for url in desc_source_urls:
                    domain = urlparse(url).netloc.replace("www.", "")
                    if url in seen or domain in BLOCKED_DOMAINS:
                        continue
                    # SSRF guard: these URLs are LLM-extracted from untrusted
                    # video descriptions — never HEAD non-http(s) schemes or
                    # hosts resolving to private/loopback/link-local IPs.
                    # Rejected URLs take the same path as a failed HEAD.
                    if not is_public_http_url(url):
                        continue
                    # Validate URL is alive (quick HEAD check)
                    try:
                        resp = httpx.head(url, timeout=5, follow_redirects=True)
                        if resp.status_code >= 400:
                            continue
                    except Exception:
                        continue
                    existing.append(
                        {"title": domain, "url": url, "snippet": "Linked in video description"}
                    )
                    seen.add(url)
                item.web_sources = existing

            item.verified_at = datetime.now(UTC)
            verified += 1

        session.flush()

        # Count remaining unverified items for this video
        remaining = (
            session.query(NewsItem)
            .filter(
                NewsItem.video_id == video.id,
                NewsItem.post_text.isnot(None),
                NewsItem.verified_at.is_(None),
            )
            .count()
        )

        v = session.get(NewsVideo, video.id)
        if v:
            if remaining == 0:
                v.status = "verified"
            else:
                logger.warning(
                    f"Video {video.id}: {remaining} items still unverified, keeping 'posted' for retry"
                )

    logger.info(f"Verified {verified}/{len(items)} posts for video {video.id} ({skipped} skipped)")
    return verified


#: The summary schema's limit for a headline (prompts/summary.txt).
HEADLINE_MAX_CHARS = 100


def _web_correction(result: dict[str, Any]) -> dict[str, Any]:
    """The parts of a CORRECTED answer that can be stored, by NewsItem field.

    Readers see headline, key facts and post together, and the verifier used
    to replace the post alone: in a sample of 40 public stories (SEO audit
    2026-10-08) 27.5 % stated a disputed claim of the video as fact and 32.5 %
    had a wrong fact or a contradiction between headline, facts and post -
    6189 headed "Evidence Supports Cast Stone Construction at Osireion" over a
    post that said the evidence does not. A part the answer leaves out, or
    gives in a shape the field cannot hold, keeps its current value.
    """
    fields: dict[str, Any] = {}
    text = result.get("corrected_text")
    if isinstance(text, str) and text.strip():
        fields["post_text"] = text.strip()
    headline = result.get("corrected_headline")
    if isinstance(headline, str) and headline.strip():
        if len(headline.strip()) <= HEADLINE_MAX_CHARS:
            fields["headline"] = headline.strip()
        else:
            logger.warning(
                f"Web verify headline over {HEADLINE_MAX_CHARS} chars, not applied: {headline[:120]!r}"
            )
    facts = result.get("corrected_facts")
    if isinstance(facts, list) and facts and all(isinstance(f, str) and f.strip() for f in facts):
        fields["facts"] = [f.strip() for f in facts]
    return fields


@dataclass(frozen=True)
class WebVerifier:
    """What a web check needs: the MiniMax client, the prompt and the calls."""

    client: Any
    prompt: str
    model: str
    chat: Any
    search: Any


def plan_aware_web_chat(
    client: Any, model: str, system: str, user_message: str, max_tokens: int
) -> str:
    """The web verifier's chat call on the Anthropic SDK path.

    The httpx path (`minimax_shared.minimax_chat`) retries a 429 three times at
    3, 6 and 9 seconds and then gives up: on a Token Plan a 429 is a quota
    state that needs a minute, not nine seconds. Six stories of the 2026-10-12
    reinstate wave ended as `failed` exactly there (Lyra log, 12.10.).
    `minimax_chat_anthropic` waits 60 s per attempt, reports the Token Plan
    message and raises the adaptive thinking floor, which is what the caller
    asks for on the contested stories.

    `client` and `model` are the httpx path's arguments and are unused: the SDK
    path builds its own client from the settings and pins MINIMAX_MODEL. The
    signature stays because WebVerifier is injected with fakes.
    """
    from pipeline.lyra.minimax_shared import minimax_chat_anthropic

    return minimax_chat_anthropic(system, user_message, max_tokens, thinking={"type": "adaptive"})


def open_web_verifier(settings: LyraSettings) -> WebVerifier | None:
    """The MiniMax side of the web check, or None without a MiniMax key."""
    try:
        from pipeline.lyra.minimax_shared import (
            MINIMAX_MODEL,
            create_minimax_client,
            minimax_search,
        )
    except ImportError:
        logger.warning("MiniMax shared module not available, skipping web verification")
        return None
    if not settings.minimax_api_key:
        return None
    return WebVerifier(
        client=create_minimax_client(settings.minimax_base_url, settings.minimax_api_key),
        prompt=WEB_VERIFY_PROMPT_PATH.read_text(encoding="utf-8"),
        model=MINIMAX_MODEL,
        chat=plan_aware_web_chat,
        search=minimax_search,
    )


def web_verify_item(
    item: NewsItem, verifier: WebVerifier, settings: LyraSettings
) -> tuple[str, dict[str, Any] | None, str | None]:
    """Web-check one story: ("ok", verdict, None) or (why not, None, why).

    "no_results" when the searches found nothing usable - nothing was checked;
    "failed" when the model call or its answer failed, with the detail naming
    which. The search results are saved to item.web_sources either way, before
    the verdict.

    The detail is what the journal records. Before it existed a failed check
    wrote `reason: null`, which reads exactly like a check that never ran - the
    six failed stories of 2026-10-12 could only be explained by reading the
    container log.
    """
    # Generate specific search queries from facts using LLM
    # (pattern mirrors angle_image_queries.py for consistency)
    queries: list[str] = []
    try:
        from pipeline.lyra.story_web_queries import generate_queries_for_item

        queries = generate_queries_for_item(item.post_text or "", item.facts or [], settings)
    except Exception as exc:
        logger.warning(
            "story %s: no search queries, searching with the post text (%s: %s)",
            item.id,
            type(exc).__name__,
            exc,
        )

    # Fall back to raw post_text if query generation failed
    if not queries:
        queries = [(item.post_text or item.headline or "")[:150]]

    # Run each query through minimax_search and collect results
    all_results: list = []
    seen_urls: set[str] = set()

    for query in queries:
        results = verifier.search(verifier.client, query)
        for r in results:
            if r.url not in seen_urls:
                all_results.append(r)
                seen_urls.add(r.url)

    if not all_results:
        return "no_results", None, "the searches returned nothing"

    # Filter blocked domains
    from urllib.parse import urlparse

    from pipeline.lyra.blocked_domains import BLOCKED_DOMAINS

    all_results = [
        r for r in all_results if urlparse(r.url).netloc.replace("www.", "") not in BLOCKED_DOMAINS
    ]
    if not all_results:
        return "no_results", None, "every search result is on the blocked-domains list"

    # Save web search sources IMMEDIATELY — don't wait for LLM verdict.
    # Fresh list, NOT the tracked JSONB value — in-place mutation +
    # reassigning the same object is invisible to SQLAlchemy's change
    # detection (lost update on web_sources).
    existing = list(item.web_sources or [])
    seen = {s["url"] for s in existing if isinstance(s, dict)}
    for r in all_results[:5]:
        if r.url not in seen:
            existing.append({"title": r.title, "url": r.url, "snippet": r.snippet})
            seen.add(r.url)
    item.web_sources = existing

    search_text = "\n".join(f"- [{r.title}]({r.url}): {r.snippet}" for r in all_results[:5])
    # All of them: a corrected list replaces the stored one as a whole.
    facts_text = "\n".join(f"- {f}" for f in (item.facts or []))

    user_msg = (
        f"Headline: {item.headline or ''}\n\n"
        f"Key facts:\n{facts_text}\n\n"
        f"Post: {item.post_text or ''}\n\n"
        f"Web search results:\n{search_text}"
    )

    try:
        # The adaptive-thinking floor, not 4,096: on the contested stories the
        # model reasons for up to ~9,000 tokens before it answers (Puma Punku,
        # 2026-10-09), and at 4,096 three of five checks answered nothing.
        response_text = verifier.chat(
            verifier.client,
            verifier.model,
            verifier.prompt,
            user_msg,
            _MINIMAX_ADAPTIVE_MAX_TOKENS_FLOOR,
        )
    except Exception as e:
        logger.warning(f"Web verify failed for item {item.id}: {e}")
        return "failed", None, f"model call failed: {e}"

    if not response_text:
        # MiniMax-M3.1-Flash can spend the whole budget reasoning and answer
        # nothing: the long prompt of 2026-10-08 did so on every story it was
        # given (reasoning_tokens = max_tokens, even at 12,000), silently, until
        # the re-verify pilot of 2026-10-09 showed it. The short prompt answers;
        # a story it still cannot settle (Baalbek's tonnage) is named here.
        logger.warning(f"Web verify got no answer for item {item.id}: reasoning used the budget")
        return "failed", None, "no answer: reasoning used the whole token budget"

    try:
        result = parse_fenced_json(response_text)
    except (json.JSONDecodeError, ValueError):
        logger.warning(f"Failed to parse web verify response for item {item.id}")
        return "failed", None, f"the answer is not JSON: {response_text[:120]!r}"

    if not isinstance(result, dict):
        logger.warning(f"Web verify returned {type(result).__name__} for item {item.id}, skipping")
        return "failed", None, f"the answer is {type(result).__name__}, not an object"
    if result.get("verdict") not in ("VERIFIED", "CORRECTED", "REJECT"):
        logger.warning("Missing or invalid web verdict for item %s", item.id)
        return "failed", None, "missing or invalid web verdict"
    return "ok", result, None


def apply_web_verdict(item: NewsItem, result: dict[str, Any], *, withdraw_on_reject: bool) -> str:
    """Apply a web check's verdict to the story; returns what happened.

    "corrected" (headline, key facts and post replaced together), "not_applied"
    (a correction with foreign script, or one without a usable part), "verified",
    "rejected" (withdrawn: significance 1, the page answers 410) or "reject_held"
    (withdraw_on_reject=False: a re-run never withdraws a published story).
    """
    verdict = result["verdict"]
    if verdict == "VERIFIED":
        return "verified"
    if verdict == "CORRECTED":
        correction = _web_correction(result)
        if not correction:
            return "not_applied"
        bleed = story_script_bleed(
            correction.get("headline"),
            [correction.get("post_text", ""), *correction.get("facts", [])],
        )
        if bleed:
            logger.warning(
                f"Web verify correction with foreign script for item {item.id}: "
                f"{bleed[:3]!r}, not applied"
            )
            return "not_applied"
        logger.info(
            f"Web verify corrected item {item.id} ({', '.join(sorted(correction))}): "
            f"{result.get('reason', '')}"
        )
        for field_name, value in correction.items():
            setattr(item, field_name, value)
        return "corrected"
    if verdict == "REJECT":
        if not withdraw_on_reject:
            return "reject_held"
        logger.info(f"Web verify unverified item {item.id}: {result.get('reason', '')}")
        item.radar_verified = False
        item.news_category = "unverified"
        item.significance = 1
        return "rejected"
    raise ValueError(f"Unknown web verdict for item {item.id}")


def _web_verify_items(items: list[NewsItem], settings: LyraSettings) -> int:
    """Web fact-check high-significance items using MiniMax search.

    Only processes items with significance >= story_web_verify_min_significance.
    Returns number of items web-checked.
    """
    min_sig = getattr(settings, "story_web_verify_min_significance", 5)
    if min_sig <= 0:
        return 0

    eligible = [i for i in items if i.significance and i.significance >= min_sig and i.post_text]
    if not eligible:
        return 0

    verifier = open_web_verifier(settings)
    if verifier is None:
        return 0
    checked = 0

    for item in eligible:
        status, result, detail = web_verify_item(item, verifier, settings)
        if status == "no_results":
            logger.info(f"Web verify skipped item {item.id}: {detail}")
            continue
        if result is None:
            logger.info(f"Web verify left item {item.id} unchanged: {detail}")
            continue
        apply_web_verdict(item, result, withdraw_on_reject=True)
        checked += 1

    if checked:
        logger.info(f"Web-verified {checked} high-significance items")
    return checked


def verify_pending_posts(settings: LyraSettings) -> int:
    """Verify posts for all videos in 'posted' status.

    Returns total number of items verified.
    """
    with get_session() as session:
        videos = session.query(NewsVideo).filter(NewsVideo.status == "posted").all()
        session.expunge_all()

    system_prompt = _load_prompt()
    total = 0
    for video in videos:
        try:
            total += verify_video_posts(video, settings, system_prompt)
        except Exception:
            logger.exception(f"Failed to verify video {video.id}, skipping")

    logger.info(f"Verified {total} posts total")
    return total
