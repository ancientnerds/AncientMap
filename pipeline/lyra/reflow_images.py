"""Reflow probative images into paragraph-anchored positions.

Move each stored image to the paragraph it illustrates. Writer-placed images,
images with no metadata and images with no usable anchor stay in place.
The obsolete generated cover is removed when a paper is reflowed.

Also dedupes stored `probative_images` by `source_url` — the live pipeline's
per-claim loop used to allow the same image (e.g. Dendera zodiac) to embed
twice. We collapse duplicates here and rewrite the stored list so future
backfills see the cleaned state.

No external API calls — uses stored metadata only.

Usage:
    python -m pipeline.lyra.reflow_images --slug SLUG             # dry-run
    python -m pipeline.lyra.reflow_images --slug SLUG --apply     # write
    python -m pipeline.lyra.reflow_images --all --apply           # skips journalled papers
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from pipeline.database import engine
from pipeline.lyra.image_fetcher import ImageCandidate
from pipeline.lyra.theo_image_captions import (
    IMAGE_SOURCE_PATTERN,
    LOCAL_IMAGE_PATTERN,
    encode_parens,
    image_markdown,
    insert_image_after_paragraph,
    resolve_section_heading,
)
from pipeline.lyra.theo_publishing import (
    fetch_unjournalled_papers,
    write_unjournalled_result,
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


# Matches every inline image block under /data/research-images/ and its
# optional caption + [Source] trailer.
_STRIP_RE = re.compile(
    r"(?<!\S)"  # not preceded by non-whitespace (avoid matching inside prose)
    rf"{LOCAL_IMAGE_PATTERN}"
    r"(?:\s*\n+\*(?P<caption>[^*\n][^*]*?)\*"
    rf"(?:\s*\n{IMAGE_SOURCE_PATTERN})?)?"
    r"\s*\n*",
    re.MULTILINE,
)


def _strip_inline_images(report: str, paths: set[str]) -> tuple[str, int]:
    """Remove only the blocks that will be replaced or deliberately retired."""
    removed = 0

    def _sub(match: re.Match) -> str:
        nonlocal removed
        if encode_parens(match["path"]) not in paths:
            return match[0]
        removed += 1
        return ""

    new = _STRIP_RE.sub(_sub, report)
    # Collapse runs of 3+ newlines left behind by removed blocks
    new = re.sub(r"\n{3,}", "\n\n", new)
    return new, removed


def _sort_key(entry: dict) -> tuple[str, int]:
    """Place earlier sections first, then by paragraph_index inside each."""
    return (entry.get("section_heading") or "", int(entry.get("paragraph_index") or 0))


def _reflow_report(report: str, probative_images: list[dict]) -> tuple[str, dict]:
    """Try each move independently, keeping the original block on failure."""
    visible: set[str] = set()
    obsolete: set[str] = set()
    for block in _STRIP_RE.finditer(report):
        path = encode_parens(block["path"])
        visible.add(path)
        if block["alt"] == "Cover" or path.endswith("/cover.png"):
            obsolete.add(path)

    removed = dropped = reflowed = no_anchor = 0
    kept_paths: set[str] = set()
    kept_sources: set[str] = set()
    current = report
    surviving: list[dict] = []

    for entry in sorted(probative_images, key=_sort_key):
        web_path = encode_parens(entry.get("web_path") or "")
        source = (entry.get("source_url") or "").strip()
        if source and source in kept_sources:
            obsolete.add(web_path)
            dropped += 1
            continue
        if web_path in kept_paths:
            continue
        surviving.append(entry)

        if not web_path:
            no_anchor += 1
            continue
        section = entry.get("section_heading") or ""
        if section != "[inline]":
            base, count = _strip_inline_images(current, {web_path})
            heading = resolve_section_heading(base, section) or section
            anchor = (entry.get("paragraph_text") or "")[:60].strip()
            cand = ImageCandidate.from_probative_entry(entry)
            md = image_markdown(cand, web_path, entry.get("rationale") or "")
            moved, strategy = insert_image_after_paragraph(base, heading, anchor, md)
            if strategy == "failed":
                no_anchor += 1
            else:
                current = moved
                visible.add(web_path)
                removed += count
                reflowed += 1

        # A stale entry without a visible image cannot replace a later copy.
        if web_path in visible:
            kept_paths.add(web_path)
            kept_sources.add(source)

    if obsolete:
        current, count = _strip_inline_images(current, obsolete - kept_paths)
        removed += count

    stats = {
        "stripped": removed,
        "duplicates_collapsed": dropped,
        "reflowed": reflowed,
        "anchor_missing": no_anchor,
        "surviving_probative": surviving,
    }
    return current, stats


def _process(paper: dict, apply: bool) -> tuple[str, dict, str]:
    slug = paper["slug"]
    try:
        result = json.loads(paper["result_json"]) if paper["result_json"] else {}
    except (json.JSONDecodeError, TypeError):
        return (slug, {}, "invalid result_json")

    report = result.get("report", "") or ""
    probative = result.get("probative_images") or []
    if not report:
        return (slug, {}, "empty report")
    if not probative:
        return (slug, {}, "no probative_images to reflow")

    new_report, stats = _reflow_report(report, probative)
    if stats["reflowed"] == 0 and stats["duplicates_collapsed"] == 0:
        return (
            slug,
            stats,
            f"no change (stripped={stats['stripped']}, anchor_missing={stats['anchor_missing']})",
        )

    if not apply:
        return (
            slug,
            stats,
            f"would reflow {stats['reflowed']} image(s), "
            f"collapse {stats['duplicates_collapsed']} dup(s), "
            f"{stats['anchor_missing']} missing anchors (dry-run)",
        )

    result["report"] = new_report
    result["probative_images"] = stats["surviving_probative"]
    with engine.connect() as conn:
        write_unjournalled_result(conn, paper["id"], result)
        conn.commit()
    return (
        slug,
        stats,
        f"reflowed {stats['reflowed']} image(s), "
        f"collapsed {stats['duplicates_collapsed']} dup(s), "
        f"{stats['anchor_missing']} missing anchors",
    )


def main() -> None:
    p = argparse.ArgumentParser(description="Reflow probative images into paragraph anchors")
    p.add_argument("--slug", type=str, default=None)
    p.add_argument("--all", action="store_true")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()

    if not args.slug and not args.all:
        logger.error("Refusing to run without --slug or --all")
        return

    if not args.apply:
        logger.info("DRY RUN — no changes written (use --apply to confirm)")

    papers = fetch_unjournalled_papers(engine, args.slug)
    if not papers:
        logger.info("No papers found.")
        return

    logger.info("Found %d paper(s)", len(papers))
    totals = {"reflowed": 0, "duplicates_collapsed": 0, "anchor_missing": 0}
    for paper in papers:
        slug, stats, reason = _process(paper, args.apply)
        logger.info("  %s — %s", slug, reason)
        for k in totals:
            totals[k] += int(stats.get(k, 0)) if stats else 0

    logger.info("")
    logger.info("=== Summary ===")
    logger.info("  Images %s: %d", "reflowed" if args.apply else "would reflow", totals["reflowed"])
    logger.info("  Duplicates collapsed: %d", totals["duplicates_collapsed"])
    logger.info("  Anchor missing: %d", totals["anchor_missing"])


if __name__ == "__main__":
    main()
