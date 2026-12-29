"""Generate news feed posts from video summaries using an LLM."""

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

from pipeline.database import NewsItem, NewsVideo, get_session
from pipeline.lyra.config import (
    LyraAPIError,
    LyraSettings,
    call_api,
    has_llm_key,
)
from pipeline.lyra.story_language import story_script_bleed
from pipeline.utils.text import normalize_name

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).parent / "prompts" / "tweet_template.txt"

POSTS_SCHEMA = {
    "type": "object",
    "properties": {
        "posts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "headline": {"type": "string"},
                    "tweet": {"type": "string"},
                    "timestamp_range": {
                        "anyOf": [{"type": "string"}, {"type": "null"}],
                    },
                },
                "required": ["headline", "tweet", "timestamp_range"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["posts"],
    "additionalProperties": False,
}


def _load_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def generate_posts_for_video(
    video: NewsVideo,
    settings: LyraSettings,
    system_prompt: str | None = None,
) -> int:
    """Generate post text for each news item of a summarized video.

    Returns number of posts generated.
    """
    if not video.summary_json:
        return 0

    if not has_llm_key(settings):
        logger.error("No LLM API key configured")
        return 0

    # One selection for the preflight, the write and the completion check.
    pending = (
        NewsItem.video_id == video.id,
        NewsItem.post_text.is_(None),
        NewsItem.news_category.is_distinct_from("duplicate"),
    )
    with get_session() as session:
        item_count = session.query(NewsItem).filter(*pending).count()
    if item_count == 0:
        logger.info(f"Video {video.id}: no DB items awaiting text — skipping API call")
        with get_session() as session:
            v = session.get(NewsVideo, video.id)
            if v:
                v.status = "posted"
        return 0

    summary_text = json.dumps(video.summary_json, indent=2)
    if system_prompt is None:
        system_prompt = _load_prompt()

    now = datetime.now(UTC)
    time_instruction = ""
    if video.published_at:
        # published_at is stored as naive UTC in the DB
        pub = (
            video.published_at.replace(tzinfo=UTC)
            if video.published_at.tzinfo is None
            else video.published_at
        )
        days_ago = (now - pub).days
        if days_ago == 0:
            time_instruction = "This content was published today."
        elif days_ago == 1:
            time_instruction = "This content was published yesterday."
        else:
            time_instruction = f"This content was published {days_ago} days ago."

    user_content = (
        f"Today's date: {now.strftime('%Y-%m-%d')}\n"
        f"{time_instruction}\n\n"
        f"Source Material:\n{summary_text}"
    )

    try:
        response = call_api(
            model=settings.model_post,
            max_tokens=settings.max_tokens,
            temperature=0.3,
            reasoning_effort="low",
            system=system_prompt,
            messages=[{"role": "user", "content": user_content}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "NewsPosts",
                    "strict": True,
                    "schema": POSTS_SCHEMA,
                },
            },
        )
    except LyraAPIError as e:
        logger.error(f"Post generation API error for {video.id}: {e}")
        return 0

    text_block = response.text or None
    if not text_block:
        logger.warning(f"Empty response content for {video.id}")
        return 0
    try:
        payload = json.loads(text_block)
    except ValueError as e:
        logger.warning(f"Failed to parse post generation JSON for {video.id}: {e}")
        return 0
    if not isinstance(payload, dict) or not isinstance(payload.get("posts"), list):
        logger.warning("Missing or invalid posts list for video %s", video.id)
        return 0
    posts_data = payload["posts"]

    with get_session() as session:
        db_video = session.get(NewsVideo, video.id)
        if not db_video:
            return 0

        # Match posts to existing news items by headline
        items = session.query(NewsItem).filter(*pending).all()

        logger.info(
            f"Video {video.id}: {len(posts_data)} LLM posts, {len(items)} DB items awaiting text"
        )
        if not items:
            logger.warning(f"Video {video.id}: no DB items to attach posts to — skipping")
            db_video.status = "posted"
            return 0

        headline_to_item: dict[str, NewsItem] = {}
        for item in items:
            if item.headline:
                headline_to_item[item.headline.strip().lower()] = item

        def _normalize_headline(h: str) -> str:
            """Fold accents and strip punctuation for fuzzy headline matching."""
            folded = normalize_name(h, remove_parentheses=False, remove_brackets=False)
            return re.sub(r"[^a-z0-9 ]", "", folded).strip()

        def _take(headline: object) -> NewsItem | None:
            """The pending story with this headline. Each story gets one post."""
            if not isinstance(headline, str):
                return None
            # Primary: exact headline match
            item = headline_to_item.pop(headline.strip().lower(), None)
            if item is not None:
                return item
            # Secondary: normalized headline match (accents, punctuation)
            norm_key = _normalize_headline(headline)
            for db_key in headline_to_item:
                if _normalize_headline(db_key) == norm_key:
                    return headline_to_item.pop(db_key)
            return None

        topics = [topic.get("headline") for topic in video.summary_json.get("key_topics") or []]
        topic_names = {_normalize_headline(name) for name in topics if isinstance(name, str)}

        def _take_by_place(place: int, headline: object) -> NewsItem | None:
            """The story of a headline the model altered: its topic has the same place.

            Only in a complete answer, one post per topic as the prompt asks, and only
            for a headline that names no topic. The place counts topics, never pending
            stories: a retry prompts with all topics but selects the unfinished stories.
            """
            if len(posts_data) != len(topics):
                return None
            if isinstance(headline, str) and _normalize_headline(headline) in topic_names:
                return None
            return _take(topics[place])

        usable: list[tuple[int, dict, str]] = []  # (place in the answer, post, cleaned text)
        for place, post_data in enumerate(posts_data):
            if not isinstance(post_data, dict):
                logger.warning(f"Malformed post data: {type(post_data).__name__}, skipping")
                continue
            post_text = post_data.get("tweet")
            if not isinstance(post_text, str):
                logger.warning("Invalid tweet for video %s", video.id)
                continue
            # Strip hashtags and parenthesized timestamp ranges before
            # consuming a matching headline. They can be the entire answer.
            post_text = re.sub(r"#\w+", "", post_text)
            post_text = re.sub(r"\s*\(\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}\)", "", post_text)
            post_text = re.sub(r"  +", " ", post_text).strip()
            if not post_text:
                logger.warning("Empty post for video %s after cleanup", video.id)
                continue

            # Script check (2026-10-01): a post with foreign script gets no item.
            # The item stays without text (no public page); while other items of
            # the video got theirs, the video stays 'summarized' and the missing
            # post is generated again next cycle.
            bleed = story_script_bleed(texts=[post_text])
            if bleed:
                logger.warning(
                    f"Post with foreign script for video {video.id}: {bleed[:3]!r}, skipping"
                )
                continue

            usable.append((place, post_data, post_text))

        # Every headline first: a place must not take the story another post names.
        by_headline = [_take(post_data.get("headline")) for _place, post_data, _text in usable]

        unmatched = 0
        count = 0
        for (place, post_data, post_text), named_item in zip(usable, by_headline, strict=True):
            headline = post_data.get("headline")
            item = named_item if named_item is not None else _take_by_place(place, headline)
            if item is None:
                unmatched += 1
                logger.warning(f"No matching pending item for headline: {headline!r}")
                continue

            item.post_text = post_text
            ts_range = post_data.get("timestamp_range")
            if ts_range:
                item.timestamp_range = ts_range
            # NULL significance signals "not yet scored" — the rescorer
            # fills it after the verify step.  Using 3 as a placeholder
            # caused infinite rescore loops (startup migration mistook
            # legitimately-scored-3 items for unscored ones).
            item.significance = None
            item.news_category = "general"
            count += 1

        # Only mark as "posted" if all items got posts — otherwise the video
        # stays "summarized" and the post generator retries next cycle.
        # Safety: if this round produced zero new matches, mark as "posted"
        # anyway to avoid infinite retry loops.
        # Flush pending post_text writes so the count below sees them
        # (SessionLocal is autoflush=False).
        session.flush()
        remaining = session.query(NewsItem).filter(*pending).count()
        if remaining == 0 or count == 0:
            db_video.status = "posted"
            if remaining > 0:
                logger.warning(
                    f"Video {video.id}: {remaining} items orphaned (no matching posts generated)"
                )
        else:
            logger.info(
                f"Video {video.id}: {remaining} items still need posts — keeping as summarized"
            )

    logger.info(f"Video {video.id}: {count} posts written, {unmatched} unmatched")
    return count


def generate_pending_posts(settings: LyraSettings) -> int:
    """Generate posts for all summarized videos that don't have posts yet.

    Returns number of posts generated.
    """
    with get_session() as session:
        pending = session.query(NewsVideo).filter(NewsVideo.status == "summarized").all()
        session.expunge_all()

    system_prompt = _load_prompt()
    total = 0
    for video in pending:
        try:
            total += generate_posts_for_video(video, settings, system_prompt)
        except Exception:
            logger.exception(f"Failed to generate posts for video {video.id}, skipping")

    logger.info(f"Generated {total} posts total")
    return total
