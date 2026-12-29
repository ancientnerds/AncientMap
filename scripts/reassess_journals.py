#!/usr/bin/env python
"""Retroactively assess and fix all existing journal entries.

Usage:
    # Dry run — show scores without fixing
    python scripts/reassess_journals.py --dry-run

    # Fix all journals
    python scripts/reassess_journals.py

    # Fix a specific article
    python scripts/reassess_journals.py --id 28

Requires:
    - DB tunnel on localhost:15432 with POSTGRES_* credentials
    - Credentials for the configured Lyra backend (even in dry runs)
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts._db_tunnel import use_pipeline_tunnel

use_pipeline_tunnel()
from scripts._journal_sources import parse_sources_from_content as _parse_sources_from_content

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="Reassess and fix journal entries")
    parser.add_argument("--dry-run", action="store_true", help="Score only, don't fix")
    parser.add_argument("--id", type=int, help="Fix a specific article ID")
    args = parser.parse_args()

    from pipeline.database import NewsArticle, get_session
    from pipeline.lyra.config import _get_settings, has_llm_key
    from pipeline.lyra.journal_assessor import assess_and_fix

    settings = _get_settings()
    if not has_llm_key(settings):
        logger.error(
            "Missing credentials for the configured Lyra backend (%s)", settings.llm_backend
        )
        sys.exit(1)

    with get_session() as session:
        if args.id:
            articles = [session.query(NewsArticle).get(args.id)]
            if not articles[0]:
                logger.error(f"Article #{args.id} not found")
                sys.exit(1)
        else:
            articles = session.query(NewsArticle).order_by(NewsArticle.created_at.asc()).all()

        if not articles:
            logger.info("No journals found.")
            return
        logger.info(f"Reassessing {len(articles)} journal(s)...")
        scores: dict[int, int] = {}

        for article in articles:
            logger.info(f"\n{'=' * 60}")
            logger.info(f"Article #{article.id}: {article.title[:60]}")
            logger.info(f"Week: {article.week_start} to {article.week_end}")

            # Parse sources from the ### Sources section
            content = article.content
            sources = _parse_sources_from_content(content)
            logger.info(f"Parsed {len(sources)} sources")

            # Run assessment with convergence
            fixed_body, result = assess_and_fix(
                content,
                sources,
                week_start=article.week_start,
                settings=settings,
                max_iterations=1 if args.dry_run else 3,
            )

            if result.iteration == 0:
                logger.warning("Article #%s skipped: no assessment was performed", article.id)
                continue
            # One dimension can require many edits. A fix count is not a prior score.
            after_score = result.score
            scores[article.id] = after_score

            # Show dimension details
            for dim, outcome in sorted(result.dimensions.items()):
                status = {True: "PASS", False: "FAIL", None: "NOT CHECKED"}[outcome]
                logger.info(f"  {dim}: {status}")

            if args.dry_run:
                logger.info(f"Score: {after_score}/10 (dry run, no fixes applied)")
            elif fixed_body != content:
                article.content = fixed_body
                # Update summary if D9 fixed it
                for fix in result.fixes_applied:
                    if fix.get("dimension") == "D9" and fix.get("corrected_summary"):
                        article.summary = fix["corrected_summary"]
                logger.info(
                    f"FIXED: {after_score}/10 "
                    f"({len(result.fixes_applied)} fixes in {result.iteration} iterations)"
                )
            else:
                logger.info(f"No changes needed: {after_score}/10")

        # Summary
        logger.info(f"\n{'=' * 60}")
        logger.info("SUMMARY")
        logger.info(f"{'=' * 60}")
        for aid, score in sorted(scores.items()):
            logger.info("Article #%s: %s/10", aid, score)
        if len(scores) != len(articles):
            logger.warning("%d journal(s) skipped", len(articles) - len(scores))
        failing = sum(score < 10 for score in scores.values())
        if failing:
            logger.info("%d journal(s) below 10/10", failing)
        elif len(scores) == len(articles):
            logger.info("All journals at 10/10!")


if __name__ == "__main__":
    main()
