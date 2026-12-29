"""Image query generator for the angle-level image research stage.

Calls MiniMax M3 with an angle's topic + description and returns 3-5 short
concrete image search queries used downstream to fan out across connectors.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from pipeline.lyra.minimax_shared import parse_fenced_json

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).parent / "prompts" / "angle_image_queries.txt"

_MAX_QUERIES = 5
_MAX_QUERY_LEN = 80  # hard cap to reject verbose LLM output


def parse_queries(raw: str, limit: int = _MAX_QUERIES) -> list[str]:
    """Parse a generator's JSON output into a deduplicated, capped list.

    Filters empty strings and anything longer than 80 chars. Preserves the
    input order. Caps at `limit` queries. An answer that is not
    ``{"queries": [...]}`` gives [] too, but is logged as broken: only an
    actual list can say that there is nothing to search for.

    Canonical implementation — story_web_queries (P7-17) and
    scripts/pick_meaningful_gallery.py import this too.
    """
    data = parse_fenced_json(raw, default=None, extract_object=True)
    raw_queries = data.get("queries") if isinstance(data, dict) else None
    if not isinstance(raw_queries, list):
        logger.warning("parse_queries: the answer has no query list: %.200r", raw)
        return []
    seen: set[str] = set()
    out: list[str] = []
    for q in raw_queries:
        if not isinstance(q, str):
            continue
        q = q.strip()
        if not q or len(q) > _MAX_QUERY_LEN:
            continue
        if q in seen:
            continue
        seen.add(q)
        out.append(q)
        if len(out) >= limit:
            break
    return out


async def generate_queries_for_angle(
    angle_topic: str,
    angle_description: str,
    settings,
) -> list[str]:
    """Ask the LLM for exploratory image queries for one angle.

    Empty results and terminal image failures skip this angle. Auth and
    quota errors propagate to the research worker.
    """
    from pipeline.lyra.minimax_shared import MiniMaxTerminalError, minimax_chat_anthropic

    system = _PROMPT_PATH.read_text(encoding="utf-8")
    user_msg = f"## Angle topic\n{angle_topic}\n\n## Angle description\n{angle_description}\n"
    try:
        raw = await asyncio.to_thread(
            minimax_chat_anthropic,
            system,
            user_msg,
            1024,
            settings,
            temperature=0.2,
        )
    except MiniMaxTerminalError as exc:
        # Optional image stage — a terminally failing query call skips this
        # angle's image research instead of surfacing into the run.
        logger.warning(
            "angle_image_queries: LLM failed terminally for angle '%s': %s",
            angle_topic[:60],
            exc,
        )
        return []
    queries = parse_queries(raw)
    if not queries:
        logger.warning(
            "angle_image_queries: parse_queries returned empty for angle '%s'",
            angle_topic[:60],
        )
    return queries
