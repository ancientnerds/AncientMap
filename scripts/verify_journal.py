#!/usr/bin/env python
"""Compare citation topics with the source titles listed in a journal.

For each [N] in the body, checks if the sentence and source share
topic relevance. The stored footer contains no source text for a factual
review or automatic repairs.

Usage:
    python scripts/verify_journal.py --id 33
    python scripts/verify_journal.py --all          # all active
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.lyra.article_checklist import _body_without_sources, _significant_keywords
from scripts._db_tunnel import connect_tunnel
from scripts._journal_sources import parse_sources_from_content

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

_FIX_ERROR = "Cannot use --fix without source text. The journal stores only titles and links."


def verify_article(article_id: int, fix: bool = False) -> dict:
    """Report title-topic matches. Keep the existing stats keys for callers."""
    if fix:
        raise ValueError(_FIX_ERROR)
    conn = connect_tunnel()
    try:
        cur = conn.cursor()
        cur.execute("SELECT title, content FROM news_articles WHERE id = %s", (article_id,))
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise ValueError(f"Article #{article_id} not found")

    title, content = row

    # Parse sources
    body = _body_without_sources(content)
    sources = {s["citation"]: s for s in parse_sources_from_content(content)}

    # Check every citation
    sentences = re.split(r"(?<=[.!?])\s+", body)
    total = 0
    verified = 0
    mismatches = []

    for sent in sentences:
        cites = re.findall(r"\[(\d+)\]", sent)
        for c in cites:
            num = int(c)
            total += 1
            src = sources.get(num)
            if src and _significant_keywords(sent) & _significant_keywords(src["label"]):
                verified += 1
            else:
                mismatches.append(
                    {
                        "citation": num,
                        "sentence": sent[:100],
                        "source": src["label"][:80] if src else None,
                    }
                )

    # Report
    print(f"\n{'=' * 60}")
    print(f"Article #{article_id}: {title[:50]}")
    print(
        f"Source title topics: {total} citations, {verified} matches, {len(mismatches)} mismatches"
    )
    if total:
        status = "DIRTY" if mismatches else "CLEAN"
        print(f"Title-topic overlap: {verified / total:.0%} — {status}")
    else:
        print("No citations to verify.")

    if mismatches:
        print("\nMismatches:")
        for mm in mismatches[:20]:
            print(f"  [{mm['citation']}] {mm['sentence'][:70]}...")
            print(f"       Source: {mm['source'] or 'missing'}")

    return {"total": total, "verified": verified, "mismatches": len(mismatches)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", type=int, help="Article ID")
    parser.add_argument("--all", action="store_true", help="All active articles")
    parser.add_argument("--fix", action="store_true", help=_FIX_ERROR)
    args = parser.parse_args()
    if args.fix:
        parser.error(_FIX_ERROR)

    if args.id:
        verify_article(args.id)
    elif args.all:
        conn = connect_tunnel()
        cur = conn.cursor()
        cur.execute("SELECT id FROM news_articles WHERE active = true ORDER BY week_start")
        ids = [r[0] for r in cur.fetchall()]
        conn.close()

        if not ids:
            print("No active articles")
            return

        mismatched = []
        uncited = []
        for aid in ids:
            result = verify_article(aid)
            if result["mismatches"] > 0:
                mismatched.append(aid)
            elif not result["total"]:
                uncited.append(aid)

        print(f"\n{'=' * 60}")
        if not mismatched and not uncited:
            print("All citation topics match their source titles.")
        if mismatched:
            print(f"Articles with mismatched citations: {mismatched}")
        if uncited:
            print(f"Articles with no citations to verify: {uncited}")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
