"""Deep site research agent for Lyra radar.

Multi-step research protocol for sites not found via DB fuzzy search:
1. LLM pre-research (generate search terms + prior knowledge)
2. Multi-source API search (Wikidata, Wikipedia, GeoNames)
3. LLM candidate selection (if ambiguous)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.lyra.config import LyraAPIError, LyraSettings, call_api
from pipeline.lyra.radar_policy import site_name
from pipeline.utils.http import fetch_with_retry
from pipeline.utils.text import normalize_transliteration

logger = logging.getLogger(__name__)

PROMPT_DIR = Path(__file__).parent / "prompts"

# --- Schemas ---

PRE_RESEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "alternative_names": {"type": "array", "items": {"type": "string"}},
        "country": {"type": "string"},
        "region": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "approximate_period": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "site_type": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "brief_description": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "well_known": {"type": "boolean"},
        "search_strategy": {"anyOf": [{"type": "string"}, {"type": "null"}]},
    },
    "required": [
        "alternative_names",
        "country",
        "region",
        "approximate_period",
        "site_type",
        "brief_description",
        "well_known",
        "search_strategy",
    ],
    "additionalProperties": False,
}

RESEARCH_SYNTHESIS_SCHEMA = {
    "type": "object",
    "properties": {
        "source": {"type": "string", "enum": ["wikidata", "wikipedia", "geonames", "none"]},
        "id": {"anyOf": [{"type": "string"}, {"type": "null"}]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "reasoning": {"type": "string"},
    },
    "required": ["source", "id", "confidence", "reasoning"],
    "additionalProperties": False,
}

# --- System prompts ---

PRE_RESEARCH_SYSTEM = "You are an archaeological research agent. Respond with JSON only."
SYNTHESIS_SYSTEM = "You are an archaeological site research agent. Pick the best match from the candidates. Respond with JSON only."

# --- API URLs ---

WIKIPEDIA_OPENSEARCH_URL = "https://en.wikipedia.org/w/api.php"
GEONAMES_SEARCH_URL = "http://api.geonames.org/searchJSON"
WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"
WIKIDATA_SEARCH_URL = "https://www.wikidata.org/w/api.php"


# --- Data classes ---


@dataclass
class ResearchResult:
    """Result of the multi-step research protocol."""

    pre_research: dict | None = None
    all_candidates: dict = field(default_factory=dict)
    best_match: dict | None = None
    search_names_used: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "pre_research": self.pre_research,
            "best_match": self.best_match,
            "search_names_used": self.search_names_used,
            "candidate_counts": {k: len(v) for k, v in self.all_candidates.items()},
        }


# --- Main entry point ---


def research_site(
    name: str,
    settings: LyraSettings,
    facts: list[str],
    video_contexts: list[dict],
) -> ResearchResult:
    """Multi-step research agent protocol.

    1. LLM pre-research (generate search terms + prior knowledge)
    2. Multi-source API search (Wikidata, Wikipedia, GeoNames)
    3. LLM candidate selection (if ambiguous)

    Always returns a ResearchResult (never None).
    """
    result = ResearchResult()
    name = site_name(name)
    if not name:
        return result

    # Step 1: LLM pre-research
    result.pre_research = _pre_research(name, settings, facts, video_contexts)

    # Build search names: original + AI-generated alternatives
    search_names = [name]
    if result.pre_research and result.pre_research.get("alternative_names"):
        for alt in result.pre_research["alternative_names"]:
            alt = site_name(alt)
            if alt and alt.lower().strip() != name.lower().strip() and alt not in search_names:
                search_names.append(alt)
    search_names = search_names[: settings.max_research_names]
    result.search_names_used = search_names

    logger.info(
        f"  [{name}] Research: searching with {len(search_names)} name variants: {search_names}"
    )

    # Step 2: Multi-source API search
    result.all_candidates = _search_all_sources(search_names, settings)

    total_candidates = sum(len(v) for v in result.all_candidates.values())
    logger.info(
        f"  [{name}] Research: found {total_candidates} candidates "
        f"(wikidata={len(result.all_candidates.get('wikidata', []))}, "
        f"wikipedia={len(result.all_candidates.get('wikipedia', []))}, "
        f"geonames={len(result.all_candidates.get('geonames', []))})"
    )

    # Step 3: Candidate selection (if we found any candidates)
    if total_candidates > 0:
        result.best_match = _select_best_candidate(
            name,
            settings,
            facts,
            result.pre_research,
            result.all_candidates,
        )
        if result.best_match:
            logger.info(
                f"  [{name}] Research: best match from {result.best_match.get('source')}: "
                f"{result.best_match.get('id', 'N/A')} (confidence: {result.best_match.get('confidence')})"
            )

    return result


# --- Step 1: Pre-Research ---


def _pre_research(
    name: str,
    settings: LyraSettings,
    facts: list[str],
    video_contexts: list[dict],
) -> dict | None:
    """Ask LLM what it knows about this site."""
    prompt_template = (PROMPT_DIR / "pre_research.txt").read_text(encoding="utf-8")

    facts_text = "\n".join(f"- {f}" for f in facts[:20]) if facts else "(none)"
    video_text = ""
    for ctx in video_contexts[:3]:
        video_text += f"  Title: {ctx.get('title', '')}\n"
        if ctx.get("description"):
            video_text += f"  Description: {ctx['description'][:300]}\n"
    video_text = video_text.strip() or "(none)"

    prompt = prompt_template.format(name=name, facts=facts_text, video_context=video_text)

    try:
        response = call_api(
            model=settings.model_identify,
            max_tokens=settings.max_tokens,
            reasoning_effort="high",
            messages=[{"role": "user", "content": prompt}],
            system=PRE_RESEARCH_SYSTEM,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "PreResearch",
                    "strict": True,
                    "schema": PRE_RESEARCH_SCHEMA,
                },
            },
        )
    except LyraAPIError as e:
        logger.warning(f"  [{name}] Pre-research API error: {e}")
        return None

    for block in response.content:
        if hasattr(block, "text") and block.text:
            try:
                result = json.loads(block.text)
                logger.info(
                    f"  [{name}] Pre-research: country={result.get('country')}, "
                    f"well_known={result.get('well_known')}, "
                    f"alternatives={len(result.get('alternative_names', []))}"
                )
                return result
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                logger.warning(f"  [{name}] Pre-research parse error: {e}")
                return None

    return None


# --- Step 2: Multi-Source API Search ---


def _search_all_sources(
    names: list[str],
    settings: LyraSettings,
) -> dict[str, list[dict]]:
    """Search all sources with multiple name variants."""
    all_candidates: dict[str, list[dict]] = {
        "wikidata": [],
        "wikipedia": [],
        "geonames": [],
    }

    names = [name for raw in names if (name := site_name(raw))]
    for name in names:
        all_candidates["wikidata"].extend(_search_wikidata(name))
        all_candidates["wikipedia"].extend(_search_wikipedia_opensearch(name))
        if settings.geonames_username:
            all_candidates["geonames"].extend(_search_geonames(name, settings.geonames_username))

    # SPARQL fallback: if basic wbsearchentities found nothing, try
    # the more specific archaeological-site-filtered SPARQL query
    if not all_candidates["wikidata"] and names:
        sparql_results = _search_wikidata_sparql(names[0])
        if sparql_results:
            all_candidates["wikidata"].extend(sparql_results)
            logger.info(
                f"  SPARQL fallback found {len(sparql_results)} candidates for '{names[0]}'"
            )

    # Deduplicate within each source (by ID, then phonetically)
    all_candidates["wikidata"] = _dedupe_by_key(all_candidates["wikidata"], "qid")
    all_candidates["wikipedia"] = _dedupe_by_key(all_candidates["wikipedia"], "title")
    all_candidates["geonames"] = _dedupe_by_key(all_candidates["geonames"], "geoname_id")

    # Cross-source phonetic dedup: if same transliterated name appears in
    # multiple sources, keep the richest entry (wikidata > wikipedia > geonames)
    all_candidates["geonames"] = _dedupe_by_transliteration(
        all_candidates["geonames"],
        all_candidates["wikidata"] + all_candidates["wikipedia"],
    )

    return all_candidates


def _dedupe_by_key(items: list[dict], key: str) -> list[dict]:
    """Deduplicate list of dicts by a key field."""
    seen = set()
    result = []
    for item in items:
        val = item.get(key)
        if val and val not in seen:
            seen.add(val)
            result.append(item)
    return result


def _dedupe_by_transliteration(
    candidates: list[dict],
    higher_priority: list[dict],
) -> list[dict]:
    """Remove candidates whose transliterated name already exists in higher_priority list."""
    priority_translits = set()
    for c in higher_priority:
        label = c.get("label") or c.get("title") or c.get("name") or ""
        t = normalize_transliteration(label)
        if t:
            priority_translits.add(t)

    result = []
    for c in candidates:
        label = c.get("label") or c.get("title") or c.get("name") or ""
        t = normalize_transliteration(label)
        if t and t in priority_translits:
            continue  # Skip — higher-priority source already has this name
        result.append(c)
    return result


def _search_wikidata(name: str) -> list[dict]:
    """Search Wikidata via wbsearchentities API."""
    try:
        resp = fetch_with_retry(
            WIKIDATA_SEARCH_URL,
            params={
                "action": "wbsearchentities",
                "search": name,
                "language": "en",
                "limit": "5",
                "format": "json",
            },
        )
        data = resp.json()
    except Exception as e:
        logger.warning(f"Wikidata search failed for '{name}': {e}")
        return []

    if data.get("error"):
        logger.warning(f"Wikidata search error for '{name}': {data['error']}")
        return []

    return [
        {
            "qid": r.get("id"),
            "label": r.get("label"),
            "description": r.get("description", ""),
            "source": "wikidata",
        }
        for r in data.get("search", [])
    ]


def _search_wikipedia_opensearch(name: str, limit: int = 5) -> list[dict]:
    """Search Wikipedia for articles matching the site name."""
    try:
        resp = fetch_with_retry(
            WIKIPEDIA_OPENSEARCH_URL,
            params={
                "action": "opensearch",
                "search": name,
                "limit": str(limit),
                "namespace": "0",
                "format": "json",
            },
        )
        data = resp.json()
    except Exception as e:
        logger.warning(f"Wikipedia opensearch failed for '{name}': {e}")
        return []

    if len(data) < 4:
        return []

    return [
        {"title": t, "description": d, "url": u, "source": "wikipedia"}
        for t, d, u in zip(data[1], data[2], data[3], strict=False)
    ]


def _search_geonames(name: str, username: str, limit: int = 5) -> list[dict]:
    """Search GeoNames for archaeological/historic sites."""
    try:
        resp = fetch_with_retry(
            GEONAMES_SEARCH_URL,
            params={
                "q": name,
                "maxRows": str(limit),
                "username": username,
                "featureClass": "S",
                "style": "FULL",
                "type": "json",
            },
        )
        data = resp.json()
    except Exception as e:
        logger.warning(f"GeoNames search failed for '{name}': {e}")
        return []

    return [
        {
            "geoname_id": p.get("geonameId"),
            "name": p.get("name"),
            "country": p.get("countryName"),
            "lat": float(p["lat"]) if p.get("lat") else None,
            "lon": float(p["lng"]) if p.get("lng") else None,
            "feature_code_name": p.get("fcodeName"),
            "wikipedia_url": p.get("wikipediaUrl"),
            "source": "geonames",
        }
        for p in data.get("geonames", [])
    ]


def _search_wikidata_sparql(name: str) -> list[dict]:
    """SPARQL search filtered to archaeological site instances."""
    # Sanitize for SPARQL string literal — whitelist approach: keep only
    # word characters (letters, digits, underscore in any script), spaces,
    # hyphens, and periods.  Everything else is stripped.
    safe_name = re.sub(r"[^\w\s\-.]", "", name, flags=re.UNICODE).strip()
    if not safe_name:
        return []

    query = f'''
    SELECT ?item ?itemLabel ?itemDescription ?coord ?countryLabel WHERE {{
      ?item rdfs:label ?label .
      FILTER(CONTAINS(LCASE(?label), LCASE("{safe_name}")))
      FILTER(LANG(?label) = "en")
      {{ ?item wdt:P31/wdt:P279* wd:Q839954 }}
      UNION {{ ?item wdt:P31/wdt:P279* wd:Q811979 }}
      UNION {{ ?item wdt:P31/wdt:P279* wd:Q570116 }}
      UNION {{ ?item wdt:P31/wdt:P279* wd:Q2065736 }}
      OPTIONAL {{ ?item wdt:P625 ?coord }}
      OPTIONAL {{ ?item wdt:P17 ?country }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
    }} LIMIT 10
    '''

    try:
        resp = fetch_with_retry(
            WIKIDATA_SPARQL_URL,
            params={"query": query, "format": "json"},
            headers={"Accept": "application/sparql-results+json"},
        )
        data = resp.json()
    except Exception as e:
        logger.warning(f"Wikidata SPARQL search failed for '{name}': {e}")
        return []

    results = []
    for binding in data.get("results", {}).get("bindings", []):
        item_uri = binding.get("item", {}).get("value", "")
        qid = item_uri.split("/")[-1] if "/entity/" in item_uri else None
        if not qid:
            continue
        results.append(
            {
                "qid": qid,
                "label": binding.get("itemLabel", {}).get("value", ""),
                "description": binding.get("itemDescription", {}).get("value", ""),
                "country": binding.get("countryLabel", {}).get("value"),
                "source": "wikidata_sparql",
            }
        )

    return results


# --- Step 3: Candidate Selection ---


def _select_best_candidate(
    name: str,
    settings: LyraSettings,
    facts: list[str],
    pre_research: dict | None,
    all_candidates: dict[str, list[dict]],
) -> dict | None:
    """Ask LLM to pick the best candidate from multi-source results."""
    # Build formatted candidates string with transliteration similarity
    formatted_parts = []
    candidate_index = {}
    idx = 1
    name_translit = normalize_transliteration(name)

    for source, candidates in all_candidates.items():
        for c in candidates[:5]:
            label = c.get("label") or c.get("title") or c.get("name") or "?"
            desc = c.get("description") or c.get("feature_code_name") or ""
            cid = c.get("qid") or c.get("url") or str(c.get("geoname_id", ""))
            country = c.get("country") or ""
            country_str = f" [{country}]" if country else ""

            # Compute transliteration similarity and annotate if close match
            cand_translit = normalize_transliteration(label)
            translit_tag = ""
            if name_translit and cand_translit and name_translit == cand_translit:
                translit_tag = " [PHONETIC MATCH]"

            formatted_parts.append(
                f"  {idx}. [{source}] {label}{country_str}: {desc} (id: {cid}){translit_tag}"
            )
            candidate_index[source, cid] = {"source": source, **c, "id": cid}
            idx += 1

    if not formatted_parts:
        return None

    # If only one candidate total, skip the AI call
    if len(formatted_parts) == 1:
        only = next(iter(candidate_index.values()))
        return {**only, "confidence": "medium", "reasoning": "only candidate"}

    prompt_template = (PROMPT_DIR / "research_synthesis.txt").read_text(encoding="utf-8")

    pre_research_summary = "No pre-research available."
    if pre_research:
        parts = []
        if pre_research.get("country"):
            parts.append(f"country: {pre_research['country']}")
        if pre_research.get("region"):
            parts.append(f"region: {pre_research['region']}")
        if pre_research.get("approximate_period"):
            parts.append(f"period: {pre_research['approximate_period']}")
        if pre_research.get("site_type"):
            parts.append(f"type: {pre_research['site_type']}")
        pre_research_summary = ", ".join(parts) if parts else "No specific details."

    facts_text = "\n".join(f"- {f}" for f in facts[:15]) if facts else "(none)"

    prompt = prompt_template.format(
        name=name,
        pre_research_summary=pre_research_summary,
        facts=facts_text,
        formatted_candidates="\n".join(formatted_parts),
    )

    try:
        response = call_api(
            model=settings.model_identify,
            max_tokens=settings.max_tokens,
            reasoning_effort="medium",
            messages=[{"role": "user", "content": prompt}],
            system=SYNTHESIS_SYSTEM,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "ResearchSynthesis",
                    "strict": True,
                    "schema": RESEARCH_SYNTHESIS_SCHEMA,
                },
            },
        )
    except LyraAPIError as e:
        logger.warning(f"  [{name}] Research synthesis API error: {e}")
        return None

    for block in response.content:
        if hasattr(block, "text") and block.text:
            try:
                result = json.loads(block.text)
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                logger.warning(f"  [{name}] Research synthesis parse error: {e}")
                return None

            if not isinstance(result, dict):
                logger.warning("Research synthesis did not return an object for %s", name)
                return None
            if result.get("source") == "none":
                return None

            # The model selects a displayed candidate. It cannot supply an
            # entity of its own or change the provenance of a matched record.
            source, chosen_id = result.get("source"), result.get("id")
            if isinstance(source, str) and isinstance(chosen_id, str) and chosen_id:
                match = candidate_index.get((source, chosen_id))
                if match is not None:
                    return {
                        **match,
                        "confidence": result.get("confidence"),
                        "reasoning": result.get("reasoning"),
                    }
            logger.warning("Research synthesis selected an unknown candidate for %s", name)
            return None

    return None
