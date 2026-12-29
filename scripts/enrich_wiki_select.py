#!/usr/bin/env python3
"""Phase 3: Multilingual Wikipedia Article Selection.

For each site with sitelinks, selects the best Wikipedia article:
- Prefers English if article > 2000 bytes
- Falls back to priority languages (local language, de, fr, it, es, etc.)
- Fetches article extract from the best source

Usage:
    python scripts/enrich_wiki_select.py
"""

import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))
from scripts.merge_rewrites import write_json_atomic
from scripts.remediation.web_queue import retry_after

_HEADERS = {
    "User-Agent": "AncientNerdsMap/1.0 (https://ancientnerds.com; contact@ancientnerds.com)",
    "Accept": "application/json",
}

OUTPUT_DIR = Path(__file__).parent.parent / "output"

# Minimum article size to be considered useful
MIN_ARTICLE_BYTES = 2000

# Seconds before each new attempt while Wikipedia throttles, fails or does not answer
RETRY_PAUSES = (5.0, 10.0, 15.0, 20.0)

# Country -> preferred local Wikipedia language
COUNTRY_LANG = {
    "Germany": "de",
    "Austria": "de",
    "Switzerland": "de",
    "France": "fr",
    "Belgium": "fr",
    "Italy": "it",
    "Spain": "es",
    "Mexico": "es",
    "Peru": "es",
    "Colombia": "es",
    "Portugal": "pt",
    "Brazil": "pt",
    "Greece": "el",
    "Turkey": "tr",
    "Egypt": "ar",
    "Iraq": "ar",
    "Syria": "ar",
    "Jordan": "ar",
    "Lebanon": "ar",
    "Libya": "ar",
    "Tunisia": "ar",
    "Algeria": "ar",
    "Morocco": "ar",
    "Iran": "fa",
    "Israel": "he",
    "Russia": "ru",
    "China": "zh",
    "Japan": "ja",
    "India": "hi",
    "Indonesia": "id",
    "Netherlands": "nl",
    "Poland": "pl",
    "Czech Republic": "cs",
    "Czechia": "cs",
    "Romania": "ro",
    "Hungary": "hu",
    "Sweden": "sv",
    "Norway": "no",
    "Denmark": "da",
    "Finland": "fi",
    "Croatia": "hr",
    "Serbia": "sr",
    "Bulgaria": "bg",
    "Albania": "sq",
    "Georgia": "ka",
    "Armenia": "hy",
}

# Priority fallback languages (after English and local)
FALLBACK_LANGS = ["de", "fr", "it", "es", "el", "tr", "ar", "ru", "pt", "nl", "pl"]


def _wiki_data(response: httpx.Response) -> dict:
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or "error" in data:
        raise ValueError(f"Wikipedia API error at {response.url}")
    return data


def _wiki_get(client: httpx.Client, url: str, params: dict | None = None) -> dict:
    """Ask Wikipedia. A throttle, a server error and a lost connection are asked again."""
    for pause in RETRY_PAUSES:
        try:
            response = client.get(url, params=params)
        except httpx.TransportError as exc:
            problem, asked = type(exc).__name__, None
        else:
            if response.status_code != 429 and response.status_code < 500:
                return _wiki_data(response)
            problem = f"HTTP {response.status_code}"
            asked = retry_after(response.headers.get("Retry-After"), time.time())
        wait = max(pause, asked or 0)
        print(f"  Wikipedia: {problem}, next attempt in {wait:.0f}s", flush=True)
        time.sleep(wait)
    return _wiki_data(client.get(url, params=params))


def _get_article_size(client: httpx.Client, lang: str, title: str) -> int:
    """Get article byte size via Wikipedia API prop=info."""
    api_url = f"https://{lang}.wikipedia.org/w/api.php"
    data = _wiki_get(
        client, api_url, {"action": "query", "titles": title, "prop": "info", "format": "json"}
    )
    query = data.get("query")
    pages = query.get("pages") if isinstance(query, dict) else None
    if not isinstance(pages, dict) or len(pages) != 1:
        raise ValueError(f"Expected one Wikipedia page for {lang}:{title}")
    page = next(iter(pages.values()))
    if not isinstance(page, dict):
        raise ValueError(f"Invalid Wikipedia page for {lang}:{title}")
    if "missing" in page:
        return 0
    length = page.get("length")
    if type(length) is not int or length < 0:
        raise ValueError(f"Invalid Wikipedia page length for {lang}:{title}")
    return length


def _get_article_extract(client: httpx.Client, lang: str, title: str) -> dict | None:
    """Fetch article extract via REST API."""
    from urllib.parse import quote

    rest_url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'), safe='')}"
    data = _wiki_get(client, rest_url)
    if data.get("type") == "disambiguation":
        return None
    extract = data.get("extract")
    if not isinstance(extract, str):
        raise ValueError(f"Invalid Wikipedia extract for {lang}:{title}")
    if not extract.strip():
        return None
    return {
        "lang": lang,
        "title": title,
        "extract": extract,
        "byte_size": len(extract.encode("utf-8")),
        "url": data.get("content_urls", {})
        .get("desktop", {})
        .get("page", f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"),
    }


def select_best_article(
    client: httpx.Client,
    sitelinks: dict[str, str],
    country: str | None,
) -> dict | None:
    """Select the best Wikipedia article for a site."""
    if not sitelinks:
        return None

    # Build priority language list
    priority_langs = ["en"]
    if country:
        local_lang = COUNTRY_LANG.get(country)
        if local_lang and local_lang not in priority_langs:
            priority_langs.append(local_lang)
    for lang in FALLBACK_LANGS:
        if lang not in priority_langs:
            priority_langs.append(lang)

    # Check article sizes for available languages
    lang_sizes: list[tuple[str, str, int]] = []
    for lang in priority_langs:
        wiki_key = lang  # sitelinks already use short lang codes
        title = sitelinks.get(wiki_key)
        if not title:
            continue

        size = _get_article_size(client, lang, title)
        lang_sizes.append((lang, title, size))

        # If English is good enough, use it immediately
        if lang == "en" and size >= MIN_ARTICLE_BYTES:
            break

        time.sleep(0.2)

    if not lang_sizes:
        return None

    # Pick best: English if >= MIN_ARTICLE_BYTES, otherwise longest
    en_entry = next((e for e in lang_sizes if e[0] == "en"), None)
    if en_entry and en_entry[2] >= MIN_ARTICLE_BYTES:
        best_lang, best_title, _ = en_entry
    else:
        # Sort by size descending, pick the largest
        lang_sizes.sort(key=lambda x: x[2], reverse=True)
        best_lang, best_title, best_size = lang_sizes[0]
        if best_size < 500:  # Too small to be useful
            return None

    # Fetch extract
    return _get_article_extract(client, best_lang, best_title)


def main() -> None:
    claims_path = OUTPUT_DIR / "enrichment_claims.json"
    if not claims_path.exists():
        print(f"Error: {claims_path} not found. Run: python scripts/enrich_fetch_claims.py")
        sys.exit(1)

    with open(claims_path, encoding="utf-8") as f:
        claims_data = json.load(f)

    # Load card_sites.json for country info
    card_sites_path = OUTPUT_DIR / "card_sites.json"
    site_countries: dict[str, str | None] = {}
    if card_sites_path.exists():
        with open(card_sites_path, encoding="utf-8") as f:
            sites = json.load(f)
        for s in sites:
            site_countries[s["site_id"]] = s.get("country")

    if not isinstance(claims_data, dict) or not isinstance(claims_data.get("claims"), dict):
        raise ValueError(f"Missing or invalid claims in {claims_path}")
    site_claims = claims_data["claims"]

    sites_with_sitelinks = {}
    for sid, entry in site_claims.items():
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid claims for {sid}")
        links = entry.get("sitelinks", {})
        if not isinstance(links, dict) or any(
            not isinstance(title, str) or not title.strip() for title in links.values()
        ):
            raise ValueError(f"Invalid sitelinks for {sid}")
        if links:
            sites_with_sitelinks[sid] = links
    total = len(sites_with_sitelinks)
    print(f"[WIKI] Selecting best articles for {total} sites with sitelinks", flush=True)

    # A stopped run leaves what it asked. An answer counts for the same links and country only.
    progress_path = OUTPUT_DIR / "enrichment_wiki_progress.json"
    asked: dict[str, dict] = {}
    if progress_path.exists():
        for site_id, entry in json.loads(progress_path.read_text(encoding="utf-8")).items():
            question = (sites_with_sitelinks.get(site_id), site_countries.get(site_id))
            if question == (entry["links"], entry["country"]):
                asked[site_id] = entry
        print(f"  Continuing a stopped run: {len(asked)} sites were already asked", flush=True)

    with httpx.Client(headers=_HEADERS, timeout=30.0, follow_redirects=True) as client:
        for site_id, links in sites_with_sitelinks.items():
            if site_id in asked:
                continue
            country = site_countries.get(site_id)
            try:
                article = select_best_article(client, links, country)
            except BaseException as exc:
                write_json_atomic(progress_path, asked)
                exc.add_note(
                    f"Stopped at site {site_id}. {len(asked)} of {total} sites are saved in "
                    f"{progress_path}. The next start goes on from there."
                )
                raise
            asked[site_id] = {"links": links, "country": country, "article": article}

            if len(asked) % 100 == 0:
                print(f"  Processed {len(asked)}/{total} sites...", flush=True)

            time.sleep(0.3)

    articles: dict[str, dict] = {
        site_id: asked[site_id]["article"]
        for site_id in sites_with_sitelinks
        if asked[site_id]["article"]
    }

    # Stats
    lang_counts: dict[str, int] = {}
    for a in articles.values():
        lang = a["lang"]
        lang_counts[lang] = lang_counts.get(lang, 0) + 1

    output = {
        "articles": articles,
        "stats": {
            "total_with_sitelinks": total,
            "articles_selected": len(articles),
            "by_language": lang_counts,
        },
    }

    output_path = OUTPUT_DIR / "enrichment_wiki.json"
    write_json_atomic(output_path, output)
    progress_path.unlink(missing_ok=True)

    print(f"\n[WIKI] Results saved to {output_path}", flush=True)
    print(f"  Articles selected: {len(articles)} / {total}", flush=True)
    print("  By language:", flush=True)
    for lang, count in sorted(lang_counts.items(), key=lambda x: -x[1]):
        print(f"    {lang}: {count}", flush=True)


if __name__ == "__main__":
    main()
