"""Backfill probative inline images for existing published research papers.

Runs `embed_probative_images()` against the stored `result_json.report` of
completed public papers that have no inline images yet. Because we no longer
have the original `image_candidate_pool` / `angles` / `registry` in storage,
every opportunity falls through to the on-demand `fetch_candidates` path —
slower than the live pipeline but behaves identically from the writer's POV.

`--replace` re-does papers that already HAVE images: their blocks are
stripped, the pipeline runs again, the hero is re-picked and files the new
set no longer references are deleted. Written for the 2026-08-31 image
rework — recovering the judge's middle verdict, widening the pre-filter and
flooring the hero size — which only takes effect on a fresh embed.

Usage:
    python -m pipeline.lyra.backfill_probative_images --slug SLUG            # dry run
    python -m pipeline.lyra.backfill_probative_images --slug SLUG --apply    # write
    python -m pipeline.lyra.backfill_probative_images --slug SLUG --apply --replace
    python -m pipeline.lyra.backfill_probative_images --all --apply          # ALL missing

Safety:
    Defaults to dry-run. When no slug is provided the command refuses to run
    unless `--all` is also passed, because probative embedding is
    LLM-expensive (one opportunity = several MiniMax calls). A paper that
    embeds nothing is left exactly as it was, `--replace` included.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from pathlib import Path

# Ensure pipeline is on path when invoked as a script
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sqlalchemy import text

from pipeline.database import engine
from pipeline.lyra.config import _get_settings
from pipeline.lyra.handlers.probative_images import embed_probative_images
from pipeline.lyra.hero_picker import pick_hero_image
from pipeline.lyra.theo_image_captions import images_per_section
from pipeline.lyra.theo_publishing import (
    JOURNALLED_PAPER_SQL,
    referenced_images,
    refuse_journalled_paper,
    write_unjournalled_result,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


_INLINE_IMG_RE = re.compile(r"!\[(?!\s*[Cc]over\b)[^\]]*\]\(/data/research-images/[^)]+\)")


def _has_inline_images(report: str) -> bool:
    """True if the paper markdown already has inline probative images
    (excluding the cover).
    """
    return bool(_INLINE_IMG_RE.search(report))


def _strip_inline_images(report: str) -> str:
    """Remove every probative image block, leaving prose and references.

    Reuses the two regexes that already describe these shapes rather than
    inventing a third: `_BLOCK_RE` for an image with its caption, and the
    renderer's `_ORPHAN_CAPTION_RE` for captions detached from any image.
    The second is not optional — galleries stack several captions under one
    image, so a block-anchored sweep alone leaves the later ones behind.

    The cover is not a probative image and stays.
    """
    from pipeline.lyra.clean_image_titles import _BLOCK_RE
    from pipeline.research_html_renderer import _ORPHAN_CAPTION_RE

    def _drop_block(m: re.Match) -> str:
        alt = m.group("alt") or ""
        return m.group(0) if alt.strip().lower().startswith("cover") else ""

    out = _BLOCK_RE.sub(_drop_block, report)
    out = _ORPHAN_CAPTION_RE.sub("", out)
    # Collapse the blank-line runs the removals leave behind.
    return re.sub(r"\n{3,}", "\n\n", out)


def _fetch_papers(slug: str | None = None) -> list[dict]:
    """Fetch public completed papers, optionally filtered by slug.

    A journalled paper changes only through theo_publish (Task 21b): --all
    skips it, --slug refuses it.
    """
    with engine.connect() as conn:
        if slug:
            refuse_journalled_paper(conn, slug)
            rows = conn.execute(
                text(
                    f"""
                    SELECT id::text, slug, question, result_json
                    FROM research_requests
                    WHERE slug = :slug AND is_public = TRUE AND status = 'completed'
                      AND NOT ({JOURNALLED_PAPER_SQL})
                    """
                ),
                {"slug": slug},
            ).fetchall()
        else:
            rows = conn.execute(
                text(
                    f"""
                    SELECT id::text, slug, question, result_json
                    FROM research_requests
                    WHERE is_public = TRUE AND status = 'completed'
                      AND NOT ({JOURNALLED_PAPER_SQL})
                    ORDER BY published_at DESC
                    """
                )
            ).fetchall()
        return [
            {
                "id": r.id,
                "slug": r.slug,
                "question": r.question,
                "result_json": r.result_json,
            }
            for r in rows
        ]


def _delete_unreferenced_images(paper_id: str, referenced_paths: list[str]) -> int:
    """Delete image files the replaced paper no longer references.

    Replace mode re-downloads under fresh names, so the previous set would
    otherwise linger on disk forever. Only this paper's own directory is
    touched, and only files absent from the new set.
    """
    from pipeline.lyra.handlers.probative_images import IMAGES_DIR

    paper_dir = IMAGES_DIR / paper_id
    if not paper_dir.is_dir():
        return 0
    keep = {Path(path).name for path in referenced_paths}
    removed = 0
    for f in paper_dir.iterdir():
        if f.is_file() and f.name not in keep:
            f.unlink(missing_ok=True)
            removed += 1
    return removed


_ALREADY_EMBEDDED = "already has inline images"
_WOULD_BACKFILL = "WOULD BACKFILL (dry-run)"


class InvalidStoredPaperError(ValueError):
    """The stored result_json of a public paper is damaged: it needs a repair, not images."""


async def _process_paper(paper: dict, apply: bool, replace: bool = False) -> tuple[str, bool, str]:
    """Embed probative images for one paper. Returns (slug, changed, reason).

    Raises InvalidStoredPaperError when the stored paper itself is damaged.
    """
    slug = paper["slug"]
    paper_id = paper["id"]
    question = paper.get("question", "") or ""

    try:
        result = json.loads(paper["result_json"]) if paper["result_json"] else {}
    except (json.JSONDecodeError, TypeError) as e:
        raise InvalidStoredPaperError(f"invalid result_json: {e}") from e

    if not isinstance(result, dict):
        raise InvalidStoredPaperError("invalid result_json shape")
    report = result.get("report")
    if not isinstance(report, str) or not report.strip():
        raise InvalidStoredPaperError("missing or invalid report")
    # Readers see the public snapshot when present. Compare image-free
    # prose before spending any calls or changing either copy. A reviewer's
    # edits cannot be overwritten by a backfill from a different draft.
    published = result.get("published_report")
    if published is not None and (not isinstance(published, str) or not published.strip()):
        raise InvalidStoredPaperError("invalid published_report")
    if not replace and _has_inline_images(published or report):
        return (slug, False, _ALREADY_EMBEDDED)
    if (
        published is not None
        and published != report
        and _strip_inline_images(published).strip() != _strip_inline_images(report).strip()
    ):
        return (slug, False, "published_report diverges from report (curated?), left untouched")
    if _has_inline_images(report):
        if not replace:
            return (slug, False, "only the draft has images, use --replace")
        report = _strip_inline_images(report)

    if not apply:
        # Dry-run: we don't want to burn LLM + MiniMax calls just to report.
        return (slug, False, _WOULD_BACKFILL)

    new_report, embedded, diversity, _strategy_counts, _skip_reasons = await embed_probative_images(
        paper_id=paper_id,
        paper_text=report,
        question=question,
        angles=[],  # not persisted — forces on-demand fetch fallback
        registry=None,
        image_candidate_pool={},  # empty pool — same effect
    )

    if not embedded:
        # In replace mode the old images are already stripped from `report`,
        # but `result` is only written below — a paper that produced nothing
        # keeps exactly what it had.
        return (slug, False, "no images embedded (on-demand fetch returned no safe candidates)")

    result["report"] = new_report
    if published is not None:
        result["published_report"] = new_report
    if replace:
        result["probative_images"] = list(embedded)
        # The old hero points into the set we just replaced; leaving it would
        # reference a file no longer in the paper. Both keys matter: a
        # published paper renders `published_hero_image` (api/routes/theo.py).
        hero = pick_hero_image(result.get("title") or question, embedded)
        result["hero_image"] = hero
        if "published_hero_image" in result:
            result["published_hero_image"] = hero
    else:
        result.setdefault("probative_images", []).extend(embedded)
    result["probative_images_diversity"] = diversity
    # The campaign's acceptance measure: the image count per section of the page
    # that is actually served. A backfill that fills the first sections and leaves
    # the tail empty used to report success — this names what it reached.
    coverage = images_per_section(result.get("published_report") or new_report)
    target = _get_settings().probative_images_target_per_section
    floor = _get_settings().probative_images_min_per_section
    empty = [name or "(hook)" for name, n in coverage.items() if n < floor]
    below_target = [name or "(hook)" for name, n in coverage.items() if n < target]
    result["probative_images_coverage"] = {
        "per_section": coverage,
        "min_per_section": floor,
        "target_per_section": target,
        "sections_without_image": empty,
        "sections_below_target": below_target,
    }

    with engine.connect() as conn:
        write_unjournalled_result(conn, paper_id, result)
        conn.commit()
    # Deleting the old files is only safe once nothing references them: after
    # the write (a paper theo_publish journalled meanwhile keeps its files),
    # and only when the public snapshot follows the new set.
    if replace:
        # A cover in the rendered Markdown can outlive the old gallery.
        # The newly picked hero belongs to the embedded set already.
        keep, issues = referenced_images(new_report, result["probative_images"], None)
        if issues:
            logger.warning("%s: incomplete image metadata, keeping files: %s", slug, issues)
        else:
            _delete_unreferenced_images(paper_id, keep)

    return (
        slug,
        True,
        f"embedded {len(embedded)} images "
        f"(sources: {', '.join(diversity.get('sources', [])) or 'n/a'})",
    )


async def backfill(slug: str | None, apply: bool, process_all: bool, replace: bool = False) -> int:
    """Return 1 for a missing, damaged or still unfilled paper, 2 for an invalid target."""
    if replace:
        logger.info("REPLACE MODE — existing images are stripped and re-embedded")
    if not apply:
        logger.info("DRY RUN — no changes written (use --apply to confirm)")

    if (process_all and slug is not None) or (not process_all and not slug):
        logger.error(
            "Specify exactly one of --slug or --all. Probative embedding is LLM-expensive."
        )
        return 2

    papers = _fetch_papers(slug)
    if not papers:
        if slug:
            logger.error("No eligible paper found for slug %r.", slug)
            return 1
        logger.info("No papers found.")
        return 0

    logger.info("Found %d paper(s) to check", len(papers))

    results: list[tuple[str, bool, str]] = []
    invalid = 0
    for paper in papers:
        logger.info("Checking: %s", paper["slug"])
        try:
            result = await _process_paper(paper, apply, replace=replace)
        except InvalidStoredPaperError as e:
            invalid += 1
            logger.error("Stored paper %s is damaged: %s", paper["slug"], e)
            continue
        results.append(result)
        status = "CHANGED" if result[1] else result[2].upper()
        logger.info("  -> %s", status)
        if result[1]:
            logger.info("     %s", result[2])

    changed = [r for r in results if r[1]]
    skipped = [r for r in results if r[2] == _ALREADY_EMBEDDED]
    would = [r for r in results if r[2] == _WOULD_BACKFILL]
    unfilled = len(results) - len(changed) - len(skipped) - len(would)

    logger.info("")
    logger.info("=== Summary ===")
    logger.info("  Total checked: %d", len(papers))
    logger.info("  Images added: %d", len(changed))
    logger.info("  Already had inline images: %d", len(skipped))
    if not apply:
        logger.info("  Would backfill on --apply: %d", len(would))
    logger.info("  Left without new images: %d", unfilled)
    logger.info("  Invalid stored papers: %d", invalid)

    if not apply and would:
        logger.info("")
        logger.info("Run with --apply to embed images in these papers:")
        for s, _, _ in would:
            logger.info("  - %s", s)
    return 1 if unfilled or invalid else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backfill probative inline images")
    parser.add_argument("--slug", type=str, default=None, help="Process only this slug")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Process every missing paper (required when --slug not given)",
    )
    parser.add_argument(
        "--apply", action="store_true", help="Write changes to DB (default is dry-run)"
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help=(
            "Strip the paper's existing images and re-embed from scratch, "
            "re-picking the hero. Without this, papers that already have "
            "images are skipped."
        ),
    )
    args = parser.parse_args()

    sys.exit(
        asyncio.run(
            backfill(slug=args.slug, apply=args.apply, process_all=args.all, replace=args.replace)
        )
    )
