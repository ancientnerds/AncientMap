"""Re-score significance of news items using a dedicated LLM call.

Runs after the verify step. Each item gets an independent significance score
based on full video context (title, channel, facts, post text), not just
the tweet the LLM wrote.

Items scored 1 (not archaeology) keep their post_text: only `significance`
changes. What removes them is the visibility gate, public_story_criteria
(pipeline/news_visibility.py) — below significance 2 an item leaves the feed,
the archive and the sitemap, and its page answers 410.

The scorer is not the only writer of 1: the verifier sets significance 1 and
category "unverified" when a post's claims are not supported
(tweet_verifier.py), and those items skip this scorer (they are no longer
NULL), so they carry no score_reason. 573 of the 876 items below 2 (2026-10-01)
are such cases; the page, the feed and the 410 treat both alike.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pipeline.database import NewsChannel, NewsItem, NewsVideo, get_session
from pipeline.lyra.config import (
    VALID_CATEGORIES,
    VALID_SPECULATIVE_TAGS,
    LyraAPIError,
    LyraSettings,
    call_api,
    has_llm_key,
)

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "rescore_significance.txt"

RESCORE_SCHEMA = {
    "type": "object",
    "properties": {
        "significance": {"type": "integer"},
        "news_category": {
            "type": "string",
            "enum": sorted(VALID_CATEGORIES),
        },
        "speculative_tag": {
            "anyOf": [
                {"type": "string", "enum": sorted(VALID_SPECULATIVE_TAGS)},
                {"type": "null"},
            ],
        },
        "reason": {"type": "string"},
    },
    "required": ["significance", "news_category", "speculative_tag", "reason"],
    "additionalProperties": False,
}


def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def apply_rescore(item: NewsItem, result: dict) -> int:
    """Write a scorer verdict onto the story; returns the new significance.

    Shared with story_reverify's reinstatement, which scores a withdrawn story
    again after it passed the web check."""
    new_sig = result["significance"]
    new_cat = result["news_category"]
    item.significance = new_sig
    item.news_category = new_cat
    # Save speculative subcategory tag (only when category is speculative)
    item.speculative_tag = result.get("speculative_tag") if new_cat == "speculative" else None
    # Save editorial judgment
    item.score_reason = result["reason"]
    return new_sig


def rescore_pending_items(settings: LyraSettings) -> int:
    """Re-score significance for items from verified videos that haven't been rescored.

    Returns number of items rescored.
    """
    if not has_llm_key(settings):
        logger.error("No LLM API key configured")
        return 0

    # Find verified videos that haven't been rescored yet
    with get_session() as session:
        videos = (
            session.query(NewsVideo)
            .filter(
                NewsVideo.status == "verified",
            )
            .all()
        )
        session.expunge_all()

    if not videos:
        return 0

    system_prompt = _load_prompt()
    total_rescored = 0

    for video in videos:
        with get_session() as session:
            items = (
                session.query(NewsItem)
                .filter(
                    NewsItem.video_id == video.id,
                    NewsItem.post_text.isnot(None),
                    NewsItem.significance.is_(None),  # Skip already-rescored items
                )
                .all()
            )

            if not items:
                # All items already rescored (or none to score) — transition video
                v = session.get(NewsVideo, video.id)
                if v:
                    v.status = "rescored"
                    logger.info(
                        f"Video {video.id}: all items already rescored, transitioning to 'rescored'"
                    )
                continue

            # Load channel name (video is detached, so query directly)
            ch = session.get(NewsChannel, video.channel_id)
            channel_name = ch.name if ch else video.channel_id

            rescored_count = 0
            skipped = 0
            for item in items:
                result = _rescore_item(item, video, channel_name, system_prompt, settings)
                if result is None:
                    skipped += 1
                    continue

                old_sig = item.significance
                new_sig = apply_rescore(item, result)
                new_cat = item.news_category

                if new_sig == 1:
                    logger.info(
                        f"Rescore item {item.id}: {old_sig} -> 1 (flagged) — {result['reason']}"
                    )
                elif old_sig != new_sig:
                    logger.info(
                        f"Rescore item {item.id}: {old_sig} -> {new_sig} [{new_cat}] — {result['reason']}"
                    )

                rescored_count += 1

            # Web fact-check high-significance items (now that significance is set)
            # Wrapped in try/except so web verify failures can't roll back rescore writes
            try:
                from pipeline.lyra.tweet_verifier import _web_verify_items

                _web_verify_items(items, settings)
            except Exception:
                logger.exception(
                    f"Web verify failed for video {video.id}, rescore writes preserved"
                )

            # Only transition if all items were processed
            v = session.get(NewsVideo, video.id)
            if v:
                if skipped == 0:
                    v.status = "rescored"
                else:
                    logger.warning(
                        f"Video {video.id}: {skipped} items skipped, keeping 'verified' for retry"
                    )

            total_rescored += rescored_count

    logger.info(f"Re-scored {total_rescored} items from {len(videos)} videos")
    return total_rescored


def score_item(session, item: NewsItem, settings: LyraSettings) -> dict | None:
    """The scorer's verdict on one story, outside the per-video cycle: the
    video and channel it needs are read through `session`."""
    video = session.get(NewsVideo, item.video_id)
    channel = session.get(NewsChannel, video.channel_id)
    return _rescore_item(
        item, video, channel.name if channel else video.channel_id, _load_prompt(), settings
    )


def _rescore_item(
    item: NewsItem,
    video: NewsVideo,
    channel_name: str,
    system_prompt: str,
    settings: LyraSettings,
) -> dict | None:
    """Call the LLM to re-score a single item. Returns parsed result or None."""
    facts_text = "\n".join(f"- {f}" for f in (item.facts or []))

    pub_date = video.published_at.strftime("%Y-%m-%d") if video.published_at else "Unknown"

    user_content = (
        f"VIDEO: {video.title}\n"
        f"CHANNEL: {channel_name}\n"
        f"PUBLISHED: {pub_date}\n"
        f"FACTS:\n{facts_text}\n"
        f"POST: {item.post_text}"
    )

    try:
        response = call_api(
            model=settings.model_rescore,
            max_tokens=settings.max_tokens,
            temperature=0.0,
            reasoning_effort="low",
            system=system_prompt,
            messages=[{"role": "user", "content": user_content}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "SignificanceScore",
                    "strict": True,
                    "schema": RESCORE_SCHEMA,
                },
            },
        )
    except LyraAPIError as e:
        logger.warning(f"Rescore API error for item {item.id}: {e}")
        return None

    text_block = response.text or None
    if not text_block:
        logger.warning(
            f"Empty rescore response for item {item.id}: "
            f"stop_reason={response.stop_reason}, "
            f"blocks={[type(b).__name__ for b in response.content]}"
        )
        return None
    try:
        result = json.loads(text_block)
    except ValueError as e:
        logger.warning(f"Bad rescore JSON for item {item.id}: {e}")
        return None

    # A score of 1 withdraws a story, while 2+ makes it public. Never turn
    # an invalid model answer into either decision by clamping or guessing.
    if not isinstance(result, dict):
        logger.warning("Non-object rescore answer for item %s", item.id)
        return None
    score = result.get("significance")
    category = result.get("news_category")
    reason = result.get("reason")
    if (
        type(score) is not int
        or not 1 <= score <= 10
        or not isinstance(category, str)
        or category not in VALID_CATEGORIES
        or not isinstance(reason, str)
        or not reason.strip()
    ):
        logger.warning("Invalid rescore fields for item %s, leaving for retry", item.id)
        return None

    # The tag is optional and decides nothing about visibility, so an unlisted one
    # does not hold the score back. It is stored as missing, never as sent.
    # apply_rescore reads it for the speculative category only.
    tag = result.get("speculative_tag")
    if tag is not None and not (isinstance(tag, str) and tag in VALID_SPECULATIVE_TAGS):
        if category == "speculative":
            logger.warning("Unlisted speculative_tag %r for item %s, not stored", tag, item.id)
        result["speculative_tag"] = None
    return result
