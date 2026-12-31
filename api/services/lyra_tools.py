"""
Lyra tool definitions and data helpers.

Contains all @tool functions, Seshat data loader, hybrid search,
and the TOOLS list exported for the agent loop.
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import cast

from langchain_core.tools import tool
from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql

from api.services import film_fact_index
from api.services.lyra_backends import CHAT_EFFORT, CHAT_THINKING, raise_on_refusal
from api.services.radar_feed import public_position
from api.services.radar_public_list import list_finds
from pipeline.database import NewsItem, get_session
from pipeline.lyra.site_search import escape_ilike
from pipeline.lyra.site_search import search_sites as _search_sites
from pipeline.lyra.text_sentences import split_sentences
from pipeline.news_visibility import public_story_criteria
from pipeline.utils.public_sites import is_retired, not_retired

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Query Decomposition
# ---------------------------------------------------------------------------

_DECOMPOSE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "DecomposedQuery",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "queries": {
                    "type": "array",
                    "items": {"type": "string"},
                }
            },
            "required": ["queries"],
            "additionalProperties": False,
        },
    },
}

_EXPAND_SYSTEM = (
    "You are a search query expander for an archaeology knowledge base. "
    "Given a user question, generate 2-3 alternative phrasings that would match "
    "different relevant documents. Include:\n"
    "1. The original question (or a cleaned-up version)\n"
    "2. A rephrasing using synonyms or related terms\n"
    "3. A more specific or concrete version if applicable\n"
    "Always keep all variants about the SAME topic — never introduce new topics. "
    "For non-English queries, generate English variants (the database is in English). "
    "Return as a JSON array of query strings."
)

_EXPAND_VAGUE_SYSTEM = (
    "You are a search query expander for an archaeology knowledge base. "
    "The user asked a vague/exploratory question. Generate 2-3 specific, "
    "searchable query variants that would surface interesting results. "
    "Focus on: recent discoveries, unusual findings, controversial debates. "
    "For non-English queries, generate English variants (the database is in English). "
    "Return as a JSON array of query strings."
)

# Vague/exploratory query detection
_VAGUE_TERMS = frozenset(
    {
        "interesting",
        "cool",
        "new",
        "recent",
        "latest",
        "intriguing",
        "fascinating",
        "notable",
        "exciting",
        "surprising",
        "weird",
        "strange",
        "best",
        "top",
        "favorite",
        "recommend",
    }
)


def _has_named_entity(query: str) -> bool:
    """True when a capitalized word appears beyond the sentence start.

    Shared heuristic — used here for vague-query detection and by
    lyra_agent._classify_intent (single definition, audit P7-17).
    """
    return any(
        w[0].isupper() and i > 0 for i, w in enumerate(query.split()) if w and w[0].isalpha()
    )


def _is_vague_query(query: str) -> bool:
    """Detect vague/exploratory queries that need expansion before retrieval."""
    words = query.lower().split()
    if len(words) > 12:
        return False
    # Named entities (uppercase words beyond sentence start) → not vague
    if _has_named_entity(query):
        return False
    # Contains vague/exploratory terms
    return bool(set(words) & _VAGUE_TERMS)


async def _expand_query(query: str, *, vague: bool = False) -> list[str]:
    """Generate 2-3 query variants to explore different phrasings.

    Uses the chat model (Claude Haiku 5.5) with a tiny prompt. Always returns the original query
    as the first variant, plus 1-2 alternative phrasings.

    For non-English queries, generates English variants since the
    database content is in English. This also provides BM25 matches
    that the original non-English query would miss.

    When vague=True, generates concrete sub-queries from exploratory questions.
    """
    import anthropic as _anthropic

    api_key = os.getenv("LYRA_ANTHROPIC_API_KEY")
    if not api_key:
        return [query]

    try:
        client = _anthropic.AsyncAnthropic(api_key=api_key, timeout=30.0)
        resp = await client.messages.create(
            model=LLM_MODEL,
            system=_EXPAND_VAGUE_SYSTEM if vague else _EXPAND_SYSTEM,
            messages=[{"role": "user", "content": query}],
            max_tokens=256,
            thinking=CHAT_THINKING,
            output_config={
                "effort": CHAT_EFFORT,
                "format": {
                    "type": "json_schema",
                    "schema": cast(dict, _DECOMPOSE_SCHEMA["json_schema"])["schema"],
                },
            },
        )
        raise_on_refusal(resp)
        raw = "".join(b.text for b in resp.content if hasattr(b, "text") and b.type == "text")
        if not raw.strip():
            return [query]
        parsed = json.loads(raw)
        queries = parsed.get("queries", [query])
        # Sanity: return at most 3, at least 1
        if not queries:
            return [query]
        return queries[:3]
    except Exception as exc:
        logger.warning(f"Query decomposition failed, using original: {exc}")
        return [query]


# Re-exported from pipeline so the Lyra container (which ships pipeline/ only)
# shares one implementation. Eight api modules import _escape_ilike from here.
_escape_ilike = escape_ilike


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

LLM_MODEL = os.getenv("LYRA_LLM_MODEL", "claude-haiku-5-5")


# ---------------------------------------------------------------------------
# Seshat polity data (loaded once from bundled JSON)
# ---------------------------------------------------------------------------

_seshat_data: dict[str, dict] | None = None


def load_seshat_polities() -> dict[str, dict]:
    """Load the shared polity lookup. Only cache a successfully read bundle."""
    global _seshat_data
    if _seshat_data is None:
        path = (
            Path(__file__).resolve().parents[2] / "ancient-nerds-map/src/data/seshat/polities.json"
        )
        data = json.loads(path.read_text(encoding="utf-8"))
        polities = data.get("polities") if isinstance(data, dict) else None
        if not isinstance(polities, dict) or not all(
            isinstance(p, dict) for p in polities.values()
        ):
            raise ValueError("Invalid Seshat bundle: expected a mapping of polities")
        _seshat_data = polities
    return _seshat_data


# ---------------------------------------------------------------------------
# Tools (LangChain @tool functions)
# ---------------------------------------------------------------------------


@tool
def search_sites(
    query: str,
    period: str | None = None,
    country: str | None = None,
    site_type: str | None = None,
    limit: int = 10,
) -> str:
    """Search archaeological sites by name, period, country, or type.

    Use when the user asks about a specific site, wants to find sites by region/period/type,
    or asks 'what sites are in X'. Results contain site UUIDs, names, coordinates, and metadata.

    Args:
        query: Search text (site name, keyword, or description fragment).
        period: Filter by period name (e.g. 'Bronze Age', 'Iron Age', 'Neolithic').
        country: Filter by country (e.g. 'Turkey', 'Egypt', 'Greece').
        site_type: Filter by site type (e.g. 'settlement', 'temple', 'burial').
        limit: Maximum results to return (default 10, max 25).
    """
    sites = _search_sites(query, period, country, site_type, limit)
    if not sites:
        return "No sites found matching the search criteria."
    return json.dumps(sites, ensure_ascii=False)


@tool
def get_site_details(site_id: str) -> str:
    """Get detailed information about a specific archaeological site by its UUID or name.

    Use to get full details about a site already identified. Returns alternate names,
    content links, coordinates, and full metadata for creating site/coord/flag/link markers.

    Args:
        site_id: The UUID or name/slug of the site.
    """
    import uuid as _uuid

    # Detect whether input is a UUID or a name/slug
    try:
        _uuid.UUID(site_id)
        is_uuid = True
    except ValueError:
        is_uuid = False

    # A retired site (E4) is gone from the platform: Lyra must not show it or link it.
    if is_uuid:
        find_sql = f"""
            SELECT s.id::text, s.name, s.lat, s.lon, s.site_type, s.period_name,
                   s.period_start, s.period_end, s.country, s.description,
                   s.source_url, s.source_id, s.thumbnail_url
            FROM unified_sites s
            WHERE s.id = CAST(:site_id AS uuid) AND {not_retired("s")}
        """
        find_params = {"site_id": site_id}
    else:
        # Name/slug lookup: replace hyphens with spaces, try exact match first (fast)
        # JOIN source_meta to prefer rich sources (ancient_nerds priority=0) over bare OSM rows
        search_name = site_id.replace("-", " ").replace("_", " ").strip()
        find_sql = f"""
            SELECT s.id::text, s.name, s.lat, s.lon, s.site_type, s.period_name,
                   s.period_start, s.period_end, s.country, s.description,
                   s.source_url, s.source_id, s.thumbnail_url
            FROM unified_sites s
            LEFT JOIN source_meta sm ON s.source_id = sm.id
            WHERE lower(s.name) = lower(:name) AND {not_retired("s")}
            ORDER BY sm.priority ASC NULLS LAST
            LIMIT 1
        """
        find_params = {"name": search_name}

    with get_session() as session:
        row = session.execute(text(find_sql), find_params).fetchone()
        if not row:
            return f"Site '{site_id}' not found."

        actual_uuid = row.id
        names_sql = """
            SELECT name, language_code, name_type
            FROM unified_site_names
            WHERE site_id = CAST(:site_id AS uuid)
            LIMIT 20
        """
        links_sql = """
            SELECT content_type, title, content_url
            FROM site_content_links
            WHERE site_id = CAST(:site_id AS uuid)
            LIMIT 10
        """
        names = session.execute(text(names_sql), {"site_id": actual_uuid}).fetchall()
        links = session.execute(text(links_sql), {"site_id": actual_uuid}).fetchall()

    site = {
        "id": row.id,
        "name": row.name,
        "lat": round(row.lat, 4),
        "lon": round(row.lon, 4),
        "type": row.site_type,
        "period": row.period_name,
        "period_start": row.period_start,
        "period_end": row.period_end,
        "country": row.country,
        "description": row.description,
        "source_url": row.source_url,
        "source": row.source_id,
        "thumbnail_url": row.thumbnail_url,
    }

    if names:
        site["alternate_names"] = [
            {"name": n.name, "lang": n.language_code, "type": n.name_type} for n in names
        ]

    if links:
        site["content_links"] = [
            {"type": l.content_type, "title": l.title, "url": l.content_url} for l in links
        ]

    return json.dumps(site, ensure_ascii=False)


#: The ids of the stories with a public page (pipeline/news_visibility.py), for the story
#: queries of the chat that are written as SQL text.
PUBLIC_STORY_IDS_SQL = str(
    select(NewsItem.id)
    .where(*public_story_criteria())
    .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
)


@tool
def search_news(
    query: str = "",
    channel: str | None = None,
    days_back: int = 30,
    limit: int = 10,
) -> str:
    """Search recent archaeological news items from YouTube channels.

    Use when the user asks about recent discoveries, news, updates, or 'what's new'.
    Results contain YouTube video_ids and channel names for creating video markers.
    For broad requests like 'what's new' or 'latest news', use query="" (empty string)
    to get all recent items. Only use specific keywords when the user asks about a topic.

    Args:
        query: Search text for headline or summary. Use "" for broad/general news requests.
        channel: Filter by channel name (optional).
        days_back: How many days back to search (default 30, max 365).
        limit: Maximum results (default 10, max 20).
    """
    query = (query or "")[:500]
    limit = max(1, min(limit, 20))
    days_back = max(1, min(days_back, 365))

    conditions = [
        f"ni.id IN ({PUBLIC_STORY_IDS_SQL})",
        "ni.created_at > NOW() - :days_interval * INTERVAL '1 day'",
    ]
    params: dict = {"days_interval": days_back, "limit": limit}

    if query:
        # Use PostgreSQL full-text search for proper stemming + accent handling.
        # "tunnels" matches "tunnel", "Sacsayhuaman" matches "Sacsayhuamán".
        # plainto_tsquery('english', ...) handles multi-word input automatically.
        conditions.append(
            "to_tsvector('english', unaccent(coalesce(ni.headline, '') || ' ' || coalesce(ni.summary, '')))"
            " @@ plainto_tsquery('english', unaccent(:q))"
        )
        params["q"] = query

    if channel:
        conditions.append("nc.name ILIKE :channel")
        params["channel"] = f"%{_escape_ilike(channel)}%"

    where = " AND ".join(conditions)
    # DISTINCT ON video_id ensures at most 1 result per video (most significant item)
    sql = f"""
        SELECT DISTINCT ON (nv.id)
               ni.id, ni.headline, ni.summary, ni.significance, ni.news_category,
               ni.timestamp_seconds, ni.site_name_extracted,
               nv.id AS video_id, nv.title AS video_title,
               nc.name AS channel_name,
               us.name AS canonical_site_name,
               ni.created_at::text AS created_at
        FROM news_items ni
        JOIN news_videos nv ON ni.video_id = nv.id
        JOIN news_channels nc ON nv.channel_id = nc.id
        LEFT JOIN unified_sites us ON ni.site_id = us.id
        WHERE {where}
        ORDER BY nv.id, ni.significance DESC NULLS LAST, ni.created_at DESC
    """
    # Wrap to apply the final ordering and limit after dedup
    sql = f"""
        SELECT * FROM ({sql}) deduped
        ORDER BY created_at DESC
        LIMIT :limit
    """

    with get_session() as session:
        result = session.execute(text(sql), params)
        rows = result.fetchall()

    if not rows:
        return "No recent news items found matching the search."

    items = []
    for r in rows:
        item = {
            "id": r.id,
            "headline": r.headline,
            "summary": r.summary[:300] if r.summary else None,
            "significance": r.significance,
            "category": r.news_category,
            "channel": r.channel_name,
            "video_id": r.video_id,
            "video_title": r.video_title,
            "site_mentioned": r.canonical_site_name or r.site_name_extracted,
            "date": r.created_at,
        }
        if r.timestamp_seconds is not None:
            item["timestamp_seconds"] = r.timestamp_seconds
            item["youtube_link"] = f"https://youtu.be/{r.video_id}?t={r.timestamp_seconds}"
        items.append(item)

    return json.dumps(items, ensure_ascii=False)


@tool
def get_empire_data(empire_id: str) -> str:
    """Get Seshat historical data for an empire/civilization.

    Use to get detailed Seshat data for a specific polity. Returns warfare, social complexity,
    economy, and crisis data for creating empire markers.

    Args:
        empire_id: The Seshat polity ID (e.g. 'it_roman_principate', 'eg_new_kingdom').
            Common IDs: eg_new_kingdom, iq_neo_assyrian, it_roman_principate,
            gr_athenian, ir_achaemenid, cn_han_dynasty, in_maurya.
    """
    polities = load_seshat_polities()
    polity = polities.get(empire_id)

    if not polity:
        # Try fuzzy match
        available = list(polities)
        matches = [k for k in available if empire_id.lower() in k.lower()]
        if matches:
            return json.dumps(
                {
                    "error": f"Polity '{empire_id}' not found. Did you mean: {matches[:5]}?",
                    "available_ids": matches[:10],
                }
            )
        return json.dumps(
            {
                "error": f"Polity '{empire_id}' not found.",
                "available_count": len(available),
                "sample_ids": available[:15],
            }
        )

    # The bundle keys its polities outside the entry. Empire markers need that key.
    return json.dumps({"polity_id": empire_id, **polity}, ensure_ascii=False)


def _semantic_dedup(
    results: list[dict],
    text_key: str = "text",
    threshold: float = 0.7,
) -> list[dict]:
    """Remove near-duplicate results using token Jaccard similarity.

    Keeps the result with higher relevance score when duplicates found.
    Falls back to trying common text fields if text_key is missing.
    """
    if len(results) <= 1:
        return results

    def _tokenize(item: dict) -> set[str]:
        text = item.get(text_key) or ""
        if not text:
            # Try common text fields as fallback
            for key in ("headline", "summary", "description", "text_preview", "name"):
                if item.get(key):
                    text += " " + item[key]
        return set(text.lower().split())

    tokens = [_tokenize(r) for r in results]
    keep = [True] * len(results)

    for i in range(len(results)):
        if not keep[i]:
            continue
        for j in range(i + 1, len(results)):
            if not keep[j]:
                continue
            if not tokens[i] or not tokens[j]:
                continue
            intersection = len(tokens[i] & tokens[j])
            union = len(tokens[i] | tokens[j])
            if union > 0 and intersection / union >= threshold:
                # Keep the one with higher relevance
                score_i = results[i].get("relevance", 0) or 0
                score_j = results[j].get("relevance", 0) or 0
                if score_i >= score_j:
                    keep[j] = False
                else:
                    keep[i] = False
                    break  # i is removed, skip remaining j comparisons

    return [r for r, k in zip(results, keep, strict=True) if k]


def _reorder_by_relevance(results: list[dict]) -> list[dict]:
    """Reorder results: most relevant at start and end, least relevant in middle.

    Research shows LLMs deprioritize content in the middle of long contexts.
    Input: results sorted by relevance (best first).
    Output: [best, 3rd, 5th, ..., 6th, 4th, 2nd] — interleaved.
    """
    if len(results) <= 2:
        return results
    start = results[::2]  # [0, 2, 4, ...]
    end = results[1::2]  # [1, 3, 5, ...]
    return start + list(reversed(end))


def _compress_chunks(
    query: str,
    results: list[dict],
    reranker,
    rerank_model: str,
    min_score: float = 0.3,
    max_sentences_per_chunk: int = 5,
) -> list[dict]:
    """Extract only query-relevant sentences from retrieved chunks.

    Splits each result's text into sentences, reranks all sentences against the
    query, and keeps only the top-scoring ones. Preserves all metadata.
    Applied to transcript and article chunks only (sites/news are already compact).
    """
    if not results or not reranker:
        return results

    text_key = "text_preview"
    # Collect all sentences with their source chunk index
    all_sentences: list[str] = []
    sentence_map: list[tuple[int, int]] = []  # (chunk_idx, sentence_idx_in_chunk)
    chunk_sentences: list[list[str]] = []

    for i, item in enumerate(results):
        text = item.get(text_key, "") or ""
        if not text.strip():
            chunk_sentences.append([])
            continue
        sentences = split_sentences(text.strip())
        chunk_sentences.append(sentences)
        for j, sent in enumerate(sentences):
            if len(sent.strip()) > 10:  # Skip tiny fragments
                all_sentences.append(sent)
                sentence_map.append((i, j))

    if not all_sentences:
        return results

    # Batch rerank all sentences in one call
    try:
        reranked = reranker.rerank(
            query, all_sentences, model=rerank_model, top_k=len(all_sentences)
        )
    except Exception as exc:
        logger.warning(f"Sentence compression rerank failed: {exc}")
        return results

    # Score each sentence
    sentence_scores: dict[tuple[int, int], float] = {}
    for r in reranked.results:
        chunk_idx, sent_idx = sentence_map[r.index]
        sentence_scores[(chunk_idx, sent_idx)] = r.relevance_score

    # Reconstruct chunks with only relevant sentences
    compressed = []
    for i, item in enumerate(results):
        if not chunk_sentences[i]:
            compressed.append(item)
            continue

        # Get scored sentences for this chunk, sorted by score desc
        scored = [
            (j, sentence_scores.get((i, j), 0.0))
            for j in range(len(chunk_sentences[i]))
            if (i, j) in sentence_scores
        ]
        scored.sort(key=lambda x: x[1], reverse=True)

        # Keep sentences above threshold or top-K, preserving original order
        keep_indices: set[int] = set()
        for j, score in scored:
            if score >= min_score or len(keep_indices) < max_sentences_per_chunk:
                keep_indices.add(j)
            if len(keep_indices) >= max_sentences_per_chunk:
                break

        if not keep_indices:
            # No sentences passed — keep the original chunk
            compressed.append(item)
            continue

        # Reconstruct text preserving original sentence order
        kept_sentences = [
            chunk_sentences[i][j] for j in sorted(keep_indices) if j < len(chunk_sentences[i])
        ]
        new_item = dict(item)
        new_item[text_key] = " ".join(kept_sentences)
        compressed.append(new_item)

    return compressed


_RERANK_INSTRUCTIONS = {
    "sites": (
        "Prioritize archaeological sites that closely match the queried time period, "
        "site type, and geographic region. Rank sites with specific descriptions "
        "and well-documented provenance higher than generic entries."
    ),
    "news": (
        "Prioritize recent archaeological discoveries and research findings that "
        "directly address the query topic. Rank items with specific site names, "
        "dates, and factual claims higher than general commentary."
    ),
    "transcripts": (
        "Prioritize transcript passages that contain specific discussions, quotes, "
        "or detailed mentions of the queried topic. Rank passages with concrete "
        "information, expert analysis, and named sites higher than passing mentions."
    ),
    "articles": (
        "Prioritize article sections that directly cover the queried topic with "
        "substantive analysis, specific findings, and cited sources. Rank sections "
        "with detailed reporting higher than brief mentions or summaries."
    ),
    "empires": (
        "Prioritize empires/civilizations that best match the queried time period, "
        "geographic region, or specific attributes (warfare, economy, governance). "
        "Rank empires with directly relevant characteristics higher than tangential matches."
    ),
    "research": (
        "Prioritize research paper sections that directly address the queried topic with "
        "in-depth analysis, cited evidence, and expert synthesis. Rank sections with "
        "specific archaeological findings and scholarly argumentation higher than summaries."
    ),
    "film_facts": (
        "Prioritize statements that answer the query itself: the same place, person, object or "
        "event. Rank a statement about another place low, even when its topic is similar."
    ),
}

_THEORY_RERANK_INSTRUCTIONS = {
    "sites": (
        "Prioritize archaeological sites associated with construction theories, "
        "alternative building methods, or debated construction techniques. "
        "Rank sites with documented engineering mysteries or contested origins higher."
    ),
    "news": (
        "Prioritize news items discussing alternative theories, construction methods, "
        "fringe hypotheses, or debates about ancient techniques. Rank items with "
        "specific claims about how things were built higher than general discovery news."
    ),
    "transcripts": (
        "Prioritize transcript passages that discuss theories, hypotheses, alternative "
        "explanations, or debates about ancient construction, materials, or techniques. "
        "Rank passages with specific arguments, evidence discussion, or expert opinions "
        "higher than passing mentions."
    ),
    "articles": (
        "Prioritize article sections covering theories, debates, alternative explanations, "
        "or construction method analysis. Rank sections with substantive argumentation higher."
    ),
    "empires": _RERANK_INSTRUCTIONS["empires"],
    "research": (
        "Prioritize research paper sections discussing theories, hypotheses, or alternative "
        "explanations with scholarly evidence and critical analysis. Rank sections with "
        "substantive argumentation and cited sources higher than passing mentions."
    ),
    "film_facts": _RERANK_INSTRUCTIONS["film_facts"],
}

#: From this rerank score on, a film fact is about the question. The collection covers a few places,
#: so its best hit for any other question is still about one of them. Measured on 2026-12-31 with 935
#: statements about eleven places: the best hit of 25 of 26 questions about those places scored 0.57
#: to 0.73 (a Spanish one 0.49), of 25 of 26 questions about other places 0.36 to 0.51 (the other,
#: about the builder of one of the places, 0.69, and that place is an answer to it).
FILM_FACT_MIN_RELEVANCE = 0.53

_THEORY_KEYWORDS = frozenset(
    {
        "theory",
        "theories",
        "hypothesis",
        "hypotheses",
        "how",
        "why",
        "built",
        "build",
        "construct",
        "construction",
        "method",
        "technique",
        "cast",
        "casting",
        "carved",
        "carving",
        "geopolymer",
        "concrete",
        "transport",
        "moved",
        "lifted",
        "fringe",
        "alternative",
        "mystery",
        "unexplained",
        "debate",
        "controversial",
        "impossible",
        "advanced",
        "lost",
        "forgotten",
        "ancient technology",
        "precision",
    }
)


def _is_theory_query(query: str) -> bool:
    """Detect theory/hypothesis questions that benefit from theory-aware reranking."""
    words = set(query.lower().split())
    return len(words & _THEORY_KEYWORDS) >= 2


# English function words — present in virtually all English queries.
# ASCII heuristic fails for German/French (few accented chars) and
# English queries with Turkish site names (Göbekli Tepe).
_EN_STOPWORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "have",
        "has",
        "had",
        "do",
        "does",
        "did",
        "will",
        "would",
        "could",
        "should",
        "may",
        "might",
        "can",
        "shall",
        "i",
        "you",
        "he",
        "she",
        "it",
        "we",
        "they",
        "my",
        "your",
        "what",
        "which",
        "who",
        "whom",
        "where",
        "when",
        "why",
        "how",
        "that",
        "this",
        "these",
        "those",
        "there",
        "here",
        "about",
        "from",
        "with",
        "without",
        "between",
        "through",
        "any",
        "some",
        "all",
        "each",
        "every",
        "both",
        "few",
        "more",
        "other",
        "such",
        "only",
        "same",
        "than",
        "too",
        "very",
        "not",
        "no",
        "nor",
        "but",
        "or",
        "and",
        "if",
        "so",
        "of",
        "in",
        "to",
        "for",
        "on",
        "at",
        "by",
    }
)


def _is_likely_english(text: str) -> bool:
    """Fast heuristic: returns True if text is likely English.

    Uses stopword presence — English text almost always contains common
    function words (the, is, are, what, about, etc.). More reliable than
    ASCII ratio for European languages sharing the Latin alphabet.
    """
    words = set(text.lower().split())
    if len(words) < 3:
        return True  # Too short to tell, assume English
    return bool(words & _EN_STOPWORDS)


class HybridSearchUnavailableError(RuntimeError):
    """Raised when the semantic search backend (Qdrant/Voyage) fails.

    A backend outage is NOT the same as "no semantic matches" — callers must
    surface this visibly (tool-error string to the LLM, or WARNING log for
    internal degradation) instead of treating it as an empty result.
    """


#: The ids among a search's site points that are retired (E4). A retired site keeps its point in
#: the Qdrant ``sites`` collection until the next index run deletes it (scripts/build_lyra_index.py,
#: nightly at 03:00 UTC): on 2026-09-25 all 78 sites the scope lane retired were still points
#: hours after the apply. The index is a cache; the database decides what is shown.
_RETIRED_AMONG_SQL = text(
    "SELECT id::text FROM unified_sites WHERE id = ANY(CAST(:ids AS uuid[])) AND " + is_retired()
)


def _drop_retired_sites(points: list) -> list:
    """``points`` of the ``sites`` collection without the retired sites, order kept."""
    if not points:
        return points
    with get_session() as session:
        rows = session.execute(_RETIRED_AMONG_SQL, {"ids": [str(p.id) for p in points]})
        retired = {str(row[0]) for row in rows}
    return [p for p in points if str(p.id) not in retired]


def _drop_hidden_stories(points: list) -> list:
    """``points`` of the ``news`` collection without the stories that have no public page.

    The index holds every story, and a new score does not change its payload
    (scripts/build_lyra_index.py). The database decides what is shown, as for sites.
    """
    if not points:
        return points
    ids = [p.payload["id"] for p in points]
    with get_session() as session:
        rows = session.execute(
            select(NewsItem.id).where(NewsItem.id.in_(ids), *public_story_criteria())
        )
        public = {row[0] for row in rows}
    return [p for p in points if p.payload["id"] in public]


def _hybrid_search(
    query: str,
    collection: str = "sites",
    limit: int = 5,
    country: str | None = None,
    period: str | None = None,
    site_type: str | None = None,
    channel: str | None = None,
) -> tuple[list[dict], int]:
    """Run hybrid dense+BM25 search with RRF fusion and reranking.

    Uses contextvars to determine which collection set and embedding backend to use.
    Returns tuple of (list of payload dicts with relevance scores, embed tokens used).
    Used by both _auto_retrieve() and the vector_search tool.

    Raises HybridSearchUnavailableError if the search backend (Qdrant/Voyage)
    fails, so an outage never masquerades as "no semantic matches".
    R2: Falls back to BM25-only inside _hybrid_search_inner if embedding fails.
    """
    try:
        return _hybrid_search_inner(query, collection, limit, country, period, site_type, channel)
    except Exception as exc:
        logger.error(f"Hybrid search failed (collection={collection}): {exc}", exc_info=True)
        raise HybridSearchUnavailableError(
            f"Hybrid search backend failed (collection={collection}): {exc}"
        ) from exc


def _hybrid_search_inner(
    query: str,
    collection: str,
    limit: int,
    country: str | None,
    period: str | None,
    site_type: str | None,
    channel: str | None,
) -> tuple[list[dict], int]:
    """Inner implementation of hybrid search (separated for clean error handling)."""
    from qdrant_client import models

    from api.services.lyra_embeddings import (
        RERANK_MODEL,
        get_embeddings,
        get_qdrant_client,
        get_reranker,
        get_sparse_model,
    )

    qdrant_collection = collection

    voyage_tokens = 0
    client = get_qdrant_client()

    # Step 1: Embed query \u2014 dense (voyage-4) + sparse (BM25)
    # R2: If Voyage API fails, fall back to BM25-only search
    embeddings = get_embeddings(usage="query")
    dense_vec = None
    try:
        dense_vec = embeddings.embed_query(query)
        voyage_tokens += embeddings.last_total_tokens
    except Exception as exc:
        logger.warning(f"Embedding failed, falling back to BM25-only: {exc}")
    sparse_vecs = list(get_sparse_model().embed([query]))
    sparse_vec = models.SparseVector(
        indices=sparse_vecs[0].indices.tolist(),
        values=sparse_vecs[0].values.tolist(),
    )

    # Step 2: Build metadata filter
    conditions: list[models.FieldCondition | models.Filter] = []
    if country:
        conditions.append(
            models.FieldCondition(key="country", match=models.MatchText(text=country))
        )
    if period:
        conditions.append(
            models.FieldCondition(key="period_name", match=models.MatchText(text=period))
        )
    if site_type:
        conditions.append(
            models.FieldCondition(key="site_type", match=models.MatchText(text=site_type))
        )
    if channel:
        conditions.append(
            models.FieldCondition(key="channel", match=models.MatchText(text=channel))
        )
    query_filter = models.Filter(must=conditions) if conditions else None  # type: ignore[arg-type]

    # Step 3: Hybrid query \u2014 prefetch dense + BM25, fuse with RRF
    # SOTA: 10:1 prefetch-to-final ratio, cap at 100 (was 3x, cap 20).
    # Wider pool lets the reranker rescue relevant results that dense or BM25
    # alone ranked lower. Cost: negligible — Qdrant prefetch is <10ms per method.
    prefetch_limit = min(limit * 10, 100)
    prefetch = []
    if dense_vec is not None:
        prefetch.append(
            models.Prefetch(
                query=dense_vec, using="dense", limit=prefetch_limit, filter=query_filter
            )
        )
    # Skip BM25 for non-English queries — BM25 tokenizes keywords that won't match
    # English-indexed documents. Dense embedding (Voyage-4) is multilingual and
    # handles cross-language retrieval natively. Empty BM25 results dilute RRF fusion.
    if _is_likely_english(query):
        prefetch.append(
            models.Prefetch(
                query=sparse_vec, using="bm25", limit=prefetch_limit, filter=query_filter
            )
        )

    if len(prefetch) > 1:
        # Hybrid: dense + BM25 fused with RRF
        results = client.query_points(
            collection_name=qdrant_collection,
            prefetch=prefetch,
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=prefetch_limit,
        )
    elif dense_vec is not None:
        # Dense-only (non-English query or BM25 skipped)
        results = client.query_points(
            collection_name=qdrant_collection,
            query=dense_vec,
            using="dense",
            limit=prefetch_limit,
            query_filter=query_filter,
        )
    else:
        # BM25-only fallback (embedding failed)
        results = client.query_points(
            collection_name=qdrant_collection,
            query=sparse_vec,
            using="bm25",
            limit=prefetch_limit,
            query_filter=query_filter,
        )

    scored_points = results.points
    if collection == "sites":
        scored_points = _drop_retired_sites(scored_points)
    elif collection == "news":
        scored_points = _drop_hidden_stories(scored_points)
    elif collection == film_fact_index.COLLECTION:
        scored_points = film_fact_index.present(scored_points)
    if not scored_points:
        return [], voyage_tokens

    # Step 4: Rerank with voyage rerank-2.5-lite \u2192 top K
    # Per Voyage docs: prepend instructions to the query for rerank-2.5-lite
    reranker = get_reranker()
    docs = [_format_payload_for_rerank(hit.payload) for hit in scored_points]
    # Use theory-aware rerank instructions for hypothesis/construction questions
    instructions = _THEORY_RERANK_INSTRUCTIONS if _is_theory_query(query) else _RERANK_INSTRUCTIONS
    instruction = instructions.get(collection, "")
    rerank_query = f"{instruction}\n{query}" if instruction else query
    reranked = reranker.rerank(rerank_query, docs, model=RERANK_MODEL, top_k=limit)
    voyage_tokens += getattr(reranked, "total_tokens", 0) or 0

    items = []
    for r in reranked.results:
        point = scored_points[r.index]
        payload = dict(point.payload or {})
        payload["id"] = str(point.id)
        payload["relevance"] = round(r.relevance_score, 3)
        items.append(payload)

    # Step 5: Compress transcript/article chunks — extract query-relevant sentences
    if collection in ("transcripts", "articles", "research") and items:
        items = _compress_chunks(query, items, reranker, RERANK_MODEL)

    return items, voyage_tokens


@tool
def vector_search(
    query: str,
    collection: str = "sites",
    limit: int = 5,
    country: str | None = None,
    period: str | None = None,
    site_type: str | None = None,
    channel: str | None = None,
) -> str:
    """Deep semantic search across sites, news, transcripts, articles, empires, research, or film_facts using hybrid dense+BM25 vectors.

    Use for deep semantic search when keyword search (search_sites, search_news) didn't find enough.
    Works across sites, news, transcripts, articles, empires, research and film_facts collections. Results contain
    collection-specific fields for creating the appropriate marker types.
    'film_facts' holds single checked statements about a few famous places, each with its original source:
    who found, moved, stole, repaired or described something, when, and what sources disagree about.
    Use it for a story, a person or a detail at a place. Name the statement's source, never this database.

    Args:
        query: Natural language query.
        collection: Which collection to search: 'sites', 'news', 'transcripts', 'articles', 'empires', 'research', or 'film_facts'.
        limit: Max results (default 5, max 20).
        country: Filter by country name (e.g. 'Turkey', 'Egypt').
        period: Filter by period name (e.g. 'Bronze Age', 'Neolithic').
        site_type: Filter by site type (e.g. 'settlement', 'temple').
        channel: Filter by channel name (e.g. 'World of Antiquity'). Works on news and transcripts collections.
    """
    _VALID_COLLECTIONS = {
        "sites",
        "news",
        "transcripts",
        "articles",
        "empires",
        "research",
        film_fact_index.COLLECTION,
    }
    if collection not in _VALID_COLLECTIONS:
        return f"Invalid collection '{collection}'. Must be one of: {', '.join(sorted(_VALID_COLLECTIONS))}"
    query = (query or "")[:500]
    limit = max(1, min(limit, 20))
    try:
        items, _vt = _hybrid_search(
            query,
            collection=collection,
            limit=limit,
            country=country,
            period=period,
            site_type=site_type,
            channel=channel,
        )
    except HybridSearchUnavailableError:
        return (
            "vector_search error: semantic search is temporarily unavailable "
            "(search backend failure). This is NOT an empty result — tell the user "
            "semantic search is down, and try search_sites or search_news instead."
        )
    if not items:
        return f"No semantic matches in '{collection}' collection."
    return json.dumps(items, ensure_ascii=False)


@tool
def search_radar(
    query: str | None = None,
    country: str | None = None,
    status: str | None = None,
    limit: int = 10,
) -> str:
    """Search Lyra's auto-discovered archaeological sites (Radar).

    Use when users ask about sites Lyra discovered, new/recent discoveries, or 'what have you found'.
    These are sites discovered by Lyra from YouTube archaeology channels,
    enriched with Wikidata/Wikipedia data. Results contain coordinates and wikipedia URLs.

    Args:
        query: Search by site name (optional).
        country: Filter by country (optional).
        status: Filter by status: 'enriched' (identified) or 'promoted' (added to map). Default: both.
        limit: Max results (default 10, max 20).
    """
    query = (query or "")[:500]
    limit = max(1, min(limit, 20))
    published = ("enriched", "promoted")
    if status is not None and status not in published:
        return f"Invalid status. Must be one of: {', '.join(published)}"

    with get_session() as session:
        rows = list_finds(session, query=query, country=country, status=status, limit=limit)

    if not rows:
        return "No Lyra discoveries found matching the search."

    items = []
    for r in rows:
        name = r["corrected_name"] or r["name"]
        item = {
            "name": name,
            "original_name": r["name"] if r["name"] != name else None,
            "status": r["enrichment_status"],
            "mentions": r["mention_count"],
            "score": r["score"],
            "country": r["country"],
            "type": r["site_type"],
            "period": r["period_name"],
            "description": (r["description"] or "")[:200],
        }
        lat, lon, _ = public_position(r)
        if lat is not None:
            item["lat"] = lat
            item["lon"] = lon
        if r["wikipedia_url"]:
            item["wikipedia"] = r["wikipedia_url"]
        items.append(item)

    return json.dumps(items, ensure_ascii=False)


@tool
def list_channels() -> str:
    """List all YouTube archaeology channels that Lyra monitors.

    Use when users ask about your sources, channels, or where news comes from.
    Results contain channel names and YouTube URLs for creating link markers.
    """
    sql = """
        SELECT nc.id, nc.name, nc.enabled,
               COUNT(nv.id) AS video_count
        FROM news_channels nc
        LEFT JOIN news_videos nv ON nc.id = nv.channel_id
        GROUP BY nc.id, nc.name, nc.enabled
        ORDER BY video_count DESC
        LIMIT 100
    """
    with get_session() as session:
        result = session.execute(text(sql))
        rows = result.fetchall()

    channels = []
    for r in rows:
        channels.append(
            {
                "name": r.name,
                "enabled": r.enabled,
                "videos_processed": r.video_count,
                "youtube_url": f"https://www.youtube.com/channel/{r.id}",
            }
        )

    return json.dumps(channels, ensure_ascii=False)


@tool
def get_site_images(
    site: str,
    limit: int = 20,
) -> str:
    """Get Wikipedia/Wikimedia Commons images for an archaeological site.

    Returns pre-formatted markdown image blocks. Include them directly in your
    response — do NOT reformat or summarize, just paste the returned text.

    Args:
        site: Site UUID or name (e.g. 'Pompeii', 'fa2293fa-5256-4a41-9e61-26844e54fde4').
        limit: Maximum images to return (default 20, max 50).
    """
    import uuid as _uuid

    limit = max(1, min(limit, 50))

    try:
        _uuid.UUID(site)
        is_uuid = True
    except ValueError:
        is_uuid = False

    # Both inputs resolve through unified_sites, so a retired site (E4) is "not found" as in
    # get_site_details. A UUID is not taken as given: Qdrant keeps a retired site's point
    # until the next nightly reindex, and a user can paste any id.
    if is_uuid:
        find_sql = f"""
            SELECT id::text FROM unified_sites
            WHERE id = CAST(:site AS uuid) AND {not_retired()}
        """
    else:
        find_sql = f"""
            SELECT id::text FROM unified_sites
            WHERE lower(name) = lower(:site) AND {not_retired()}
            LIMIT 1
        """
    with get_session() as session:
        row = session.execute(text(find_sql), {"site": site}).fetchone()
        if not row:
            return f"Site '{site}' not found."
        site_id = row.id

    sql = """
        SELECT filename, original_url, commons_page_url,
               author, author_url, license, license_url,
               title, is_hero, is_lead, source_type, width, height, site_id
        FROM wiki_images
        WHERE site_id = CAST(:site_id AS uuid)
        ORDER BY sort_order
        LIMIT :limit
    """
    with get_session() as session:
        result = session.execute(text(sql), {"site_id": site_id, "limit": limit})
        rows = result.fetchall()

    # Fallback: if no images for this UUID, check other sites with the same name
    # (handles duplicates across sources like ancient_nerds vs osm_historic)
    if not rows:
        fallback_sql = f"""
            SELECT wi.filename, wi.original_url, wi.commons_page_url,
                   wi.author, wi.author_url, wi.license, wi.license_url,
                   wi.title, wi.is_hero, wi.is_lead, wi.source_type,
                   wi.width, wi.height, wi.site_id
            FROM wiki_images wi
            JOIN unified_sites us_img ON us_img.id = wi.site_id
            JOIN unified_sites us_req ON us_req.id = CAST(:site_id AS uuid)
            WHERE unaccent(lower(us_img.name)) = unaccent(lower(us_req.name))
              AND {not_retired("us_img")}
            ORDER BY wi.sort_order
            LIMIT :limit
        """
        with get_session() as session:
            result = session.execute(text(fallback_sql), {"site_id": site_id, "limit": limit})
            rows = result.fetchall()

    if not rows:
        return f"No cached images found for site '{site}'. Images may not have been downloaded yet."

    parts = []
    for r in rows:
        sid_short = str(r.site_id).replace("-", "")[:8]
        url = f"https://ancientnerds.com/data/images/wiki/{sid_short}/{r.filename}"
        title = r.title or "Image"
        attribution = []
        if r.author:
            attribution.append(r.author)
        if r.license:
            attribution.append(r.license)
        attr_str = " · ".join(attribution) if attribution else ""
        commons = r.commons_page_url or ""
        if attr_str and commons:
            attr_line = f"*[{attr_str}]({commons})*"
        elif attr_str:
            attr_line = f"*{attr_str}*"
        else:
            attr_line = ""
        parts.append(f"![{title}]({url})")
        if attr_line:
            parts.append(attr_line)
        if commons:
            parts.append(f"commons_page_url: {commons}")

    return "\n\n".join(parts)


def _format_payload_for_rerank(payload: dict) -> str:
    """Format a Qdrant payload dict into text for the reranker."""
    parts = []
    if payload.get("name"):
        parts.append(payload["name"])
    if payload.get("headline"):
        parts.append(payload["headline"])
    if payload.get("title"):
        parts.append(payload["title"])
    if payload.get("video_title"):
        parts.append(payload["video_title"])
    if payload.get("site_type"):
        parts.append(f"Type: {payload['site_type']}")
    if payload.get("period_name"):
        parts.append(f"Period: {payload['period_name']}")
    if payload.get("country"):
        parts.append(f"Country: {payload['country']}")
    if payload.get("description"):
        parts.append(payload["description"][:500])
    if payload.get("summary"):
        parts.append(payload["summary"][:500])
    if payload.get("text_preview"):
        parts.append(payload["text_preview"][:1500])
    if payload.get("channel"):
        parts.append(f"Channel: {payload['channel']}")
    if payload.get("polity_id"):
        parts.append(f"Polity: {payload['polity_id']}")
    if payload.get("region"):
        parts.append(f"Region: {payload['region']}")
    if payload.get("capital"):
        parts.append(f"Capital: {payload['capital']}")
    if payload.get("start_year") is not None:
        parts.append(f"Period: {payload.get('start_year')} to {payload.get('end_year')}")
    return " | ".join(parts)


@tool(response_format="content_and_artifact")
def search_articles(
    query: str,
    limit: int = 5,
) -> tuple[str, tuple[list[dict], int] | None]:
    """Search Lyra's weekly archaeological digest articles.

    Use when users ask about weekly summaries or want a digest of recent findings.
    These are magazine-quality articles generated from the week's most significant
    discoveries across all monitored YouTube channels.

    Args:
        query: What to search for in articles.
        limit: Max results (default 5, max 10).
    """
    query = (query or "").strip()[:500]
    limit = max(1, min(limit, 10))
    if not query:
        return "No query provided. Please specify what to search for in articles.", None

    try:
        items, tokens = _hybrid_search(query, collection="articles", limit=limit)
    except HybridSearchUnavailableError:
        return (
            "search_articles error: semantic search is temporarily unavailable "
            "(search backend failure). This is NOT an empty result — tell the user "
            "article search is down right now.",
            None,
        )
    # Keep the exact passages behind the answer for the agent's marker catalogue.
    artifact = (items, tokens)
    if not items:
        return "No article passages found matching the search.", artifact

    lines = [f"Found {len(items)} article passage{'s' if len(items) != 1 else ''}:\n"]
    for i, item in enumerate(items, 1):
        title = item.get("title", "Untitled")
        week_start = item.get("week_start", "")
        preview = item.get("text_preview", "")
        summary = item.get("summary", "")

        # Format week range
        week_label = ""
        if week_start:
            week_label = f" (week of {week_start[:10]})"

        lines.append(f"{i}. **{title}**{week_label}")
        if summary:
            lines.append(f"   *{summary[:200]}*")
        if preview:
            lines.append(f"   > {preview}")
        lines.append("")

    return "\n".join(lines), artifact


@tool(response_format="content_and_artifact")
def search_empires(
    query: str,
    limit: int = 5,
) -> tuple[str, list[dict] | None]:
    """Search ancient empires and civilizations using Seshat historical data.

    Use when users ask about empires, civilizations, or want to find polities by attributes.
    Returns matched empires with key facts, polity IDs, and wikipedia URLs for creating
    empire and link markers. Use get_empire_data(polity_id) for full details.

    Args:
        query: What to search for (e.g. 'largest army', 'iron age mesopotamia', 'naval power').
        limit: Max results (default 5, max 10).
    """
    query = (query or "")[:500]
    limit = max(1, min(limit, 10))

    try:
        items, _vt = _hybrid_search(query, collection="empires", limit=limit)
    except HybridSearchUnavailableError:
        return (
            "search_empires error: semantic search is temporarily unavailable "
            "(search backend failure). This is NOT an empty result — tell the user "
            "empire search is down right now.",
            None,
        )
    if not items:
        return "No empires found matching the search.", items

    lines = [f"Found {len(items)} empire{'s' if len(items) != 1 else ''}:\n"]
    for i, item in enumerate(items, 1):
        name = item.get("name", "Unknown")
        polity_id = item.get("polity_id", "")
        start = item.get("start_year", "?")
        end = item.get("end_year", "?")
        capital = item.get("capital", "unknown")
        territory = item.get("territory")
        population = item.get("population")
        region = item.get("region", "")
        languages = item.get("languages", [])

        lines.append(f"{i}. **{name}** ({start} to {end})")
        lines.append(f"   - Polity ID: `{polity_id}`")
        lines.append(f"   - Capital: {capital} | Region: {region}")
        if territory:
            if isinstance(territory, (int, float)):
                lines.append(f"   - Territory: {territory:,} sq km")
            else:
                lines.append(f"   - Territory: {territory} sq km")
        if population:
            if isinstance(population, (int, float)):
                lines.append(f"   - Population: {population:,}")
            else:
                lines.append(f"   - Population: {population}")
        if languages:
            lines.append(f"   - Languages: {', '.join(languages)}")
        wiki = item.get("wikipedia_url")
        if wiki:
            lines.append(f"   - [Wikipedia]({wiki})")
        lines.append(
            f"   Use `get_empire_data('{polity_id}')` for full warfare, economy, and crisis data."
        )
        lines.append("")

    # The matches themselves feed the agent's marker catalogue, as in search_articles.
    return "\n".join(lines), items


# ---------------------------------------------------------------------------
# Exported tools list
# ---------------------------------------------------------------------------

TOOLS = [
    search_sites,
    get_site_details,
    search_news,
    get_empire_data,
    vector_search,
    search_radar,
    list_channels,
    get_site_images,
    search_articles,
    search_empires,
]
