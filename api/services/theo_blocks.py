"""Theo research paper block splitter.

Splits a Theo paper markdown body into individually-approvable blocks for the
per-section approval editor (`docs/superpowers/plans/2026-04-21-*.md`).

Critical design rule: **parse-only, no re-stringify.** The paper markdown
contains shapes we cannot round-trip losslessly through `mdast-util-to-markdown`
or `markdown_it_py`'s renderer:

- `wireCitationAnchors` escape sequences `[\\[N\\]](#ref-N)`
- Custom link protocols `site:`, `lyra-video:`, `youtube:`
- The strict inline-figure pattern
  `![alt](/data/research-images/...)\\n\\n*caption*\\n[Source](url)`
  (see `galleryParser.ts` → `FIGURE_RE`)

So we parse with `markdown-it-py`, use `token.map` line offsets to slice raw
markdown out of the original source, and keep the byte sequence intact.

Snapshot invariant: ``"".join(b["content"] for b in blocks) == original_body``
(modulo the trailing newline normalization performed when segments are emitted).

Block IDs use the content hash plus an occurrence suffix for identical blocks.
An edit is written into the report. Its decision names the block as the report
holds it after the citation audit. Other content changes reset the block to
pending.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from markdown_it import MarkdownIt

from pipeline.lyra.theo_citations import (
    CitationRegistry,
    _find_references_heading,
    finalize_references,
    normalize_grouped_markers,
    parse_references_section,
    validate_paper_artifact,
)
from pipeline.lyra.theo_image_captions import clean_gallery_alt as _clean_alt

logger = logging.getLogger(__name__)

# A rejected hero is an explicit JSON null. Only a missing snapshot (SQL NULL)
# allows a legacy card to use the original image. Extract "src" after this choice.
PUBLISHED_HERO_SQL = (
    "COALESCE(r.result_json::jsonb->'published_hero_image', r.result_json::jsonb->'hero_image')"
)

# Mirror of the frontend regex in `ancient-nerds-map/src/components/theo/galleryParser.ts`.
# Keep these two in sync.
_FIGURE_RE = re.compile(
    r"!\[(?P<alt>[^\]]*)\]\((?P<src>/data/research-images/[^)]+)\)"
    r"(?:\s*\n\n\*(?P<caption>[^*\n][^*]*?)\*"
    r"(?:\s*\n\[Source\]\((?P<url>[^)]+)\))?)?"
)


@dataclass
class Block:
    """One reviewable block in a Theo paper."""

    block_id: str
    content_hash: str
    position: dict[str, int]
    kind: str
    content: str
    # Only populated for figure / mosaic kinds. Frontend uses this to render
    # the image(s) identically to the read-only view without re-parsing.
    figures: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "block_id": self.block_id,
            "content_hash": self.content_hash,
            "position": self.position,
            "kind": self.kind,
            "content": self.content,
        }
        if self.figures:
            out["figures"] = self.figures
        return out


# ---------------------------------------------------------------------------
# Figure/mosaic segmentation — Python port of `splitIntoImageSegments` in
# `ancient-nerds-map/src/components/theo/galleryParser.ts`.
# ---------------------------------------------------------------------------


@dataclass
class _Segment:
    kind: str  # 'text' | 'figure' | 'mosaic'
    content: str = ""
    figures: list[dict[str, str]] = field(default_factory=list)


def _split_into_image_segments(md: str) -> list[_Segment]:
    matches: list[tuple[int, int, dict[str, str]]] = []
    for m in _FIGURE_RE.finditer(md):
        matches.append(
            (
                m.start(),
                m.end(),
                {
                    "src": m.group("src") or "",
                    "title": _clean_alt(m.group("alt") or ""),
                    "caption": (m.group("caption") or "").strip(),
                    "sourceUrl": m.group("url") or "",
                },
            )
        )

    if not matches:
        return [_Segment(kind="text", content=md)]

    # Group adjacent image matches separated only by whitespace → mosaic.
    groups: list[dict[str, Any]] = []
    for start, end, figure in matches:
        if groups and md[groups[-1]["end"] : start].strip() == "":
            groups[-1]["end"] = end
            groups[-1]["figures"].append(figure)
        else:
            groups.append({"start": start, "end": end, "figures": [figure]})

    segments: list[_Segment] = []
    cursor = 0
    for group in groups:
        if group["start"] > cursor:
            segments.append(_Segment(kind="text", content=md[cursor : group["start"]]))
        # Carry the exact raw markdown slice (including caption / source trailer
        # and any inter-figure whitespace for mosaics) as the segment content so
        # concatenating block.content round-trips to the original paper byte-
        # for-byte.
        raw = md[group["start"] : group["end"]]
        if len(group["figures"]) == 1:
            segments.append(_Segment(kind="figure", content=raw, figures=group["figures"]))
        else:
            segments.append(_Segment(kind="mosaic", content=raw, figures=group["figures"]))
        cursor = group["end"]
    if cursor < len(md):
        segments.append(_Segment(kind="text", content=md[cursor:]))
    return segments


# ---------------------------------------------------------------------------
# Text-segment splitting — markdown-it-py token.map → raw slices.
# ---------------------------------------------------------------------------


# Block-opening tokens we treat as independent reviewable units. Nested blocks
# (e.g. a paragraph inside a list item) are NOT split out — the outer list is
# one decision.
_BLOCK_OPEN_TO_KIND = {
    "paragraph_open": "paragraph",
    "heading_open": "heading",
    "bullet_list_open": "list",
    "ordered_list_open": "list",
    "blockquote_open": "blockquote",
    "table_open": "table",
}
_STANDALONE_BLOCK_TO_KIND = {
    "fence": "code",
    "code_block": "code",
    "hr": "hr",
    "html_block": "html",
}


def _compute_line_offsets(text: str) -> list[int]:
    """Return char offset of start of each line, plus one past-the-end."""
    offsets = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            offsets.append(i + 1)
    # Past-the-end marker so last block can slice to len(text).
    offsets.append(len(text))
    return offsets


def _top_level_block_starts(md: str) -> list[tuple[int, str]]:
    """Return [(start_line, kind), ...] for each top-level block in the text.

    Only emits the outermost token for each block — paragraph_open inside a
    list_item is skipped because the list as a whole is one decision.
    """
    parser = MarkdownIt("commonmark").enable("table").enable("strikethrough")
    tokens = parser.parse(md)
    starts: list[tuple[int, str]] = []
    for tok in tokens:
        if tok.level != 0:
            continue
        if tok.map is None:
            continue
        if tok.type in _BLOCK_OPEN_TO_KIND:
            starts.append((tok.map[0], _BLOCK_OPEN_TO_KIND[tok.type]))
        elif tok.type in _STANDALONE_BLOCK_TO_KIND:
            starts.append((tok.map[0], _STANDALONE_BLOCK_TO_KIND[tok.type]))
    # markdown-it-py already emits tokens in document order, but sort to be safe.
    starts.sort(key=lambda p: p[0])
    return starts


def _split_text_segment(md: str) -> list[tuple[str, str]]:
    """Split a text segment into (kind, raw_content) pairs with byte-exact fidelity.

    Every character of `md` appears in exactly one returned block (leading
    whitespace is prepended to the first block; trailing whitespace is appended
    to the last block) so concatenation reconstructs the segment.
    """
    if not md:
        return []

    starts = _top_level_block_starts(md)
    if not starts:
        # No recognisable blocks — treat the whole segment as one paragraph.
        return [("paragraph", md)]

    line_offsets = _compute_line_offsets(md)
    blocks: list[tuple[str, str]] = []
    for i, (start_line, kind) in enumerate(starts):
        char_start = line_offsets[start_line]
        if i + 1 < len(starts):
            char_end = line_offsets[starts[i + 1][0]]
        else:
            char_end = len(md)
        # First block owns any leading whitespace in the segment.
        if i == 0 and char_start > 0:
            char_start = 0
        blocks.append((kind, md[char_start:char_end]))
    return blocks


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _normalize_for_hash(content: str) -> str:
    """Stable normalization for content hashing — strip outer whitespace only.

    Whitespace-only differences between saves don't spuriously reset decisions.
    Anything stronger (unicode normalization, newline canonicalization) risks
    collapsing semantically-distinct markdown.
    """
    return content.strip()


def _hash_content(content: str) -> str:
    return hashlib.sha1(_normalize_for_hash(content).encode("utf-8")).hexdigest()[:10]


def split_paper_into_blocks(report: str) -> list[Block]:
    """Split a Theo paper body into reviewable blocks.

    Figures and mosaics become their own blocks (the entire raw markdown match
    is the content). Text segments are further split via markdown-it-py so each
    paragraph / heading / list / blockquote / table / code block is independent.

    Args:
        report: The full paper markdown (`result_json.report`).

    Returns:
        Ordered list of Block objects. Concatenating `block.content` across all
        blocks reproduces `report` byte-for-byte (modulo the split boundary of
        the figure regex, which consumes trailing whitespace inside the match).
    """
    segments = _split_into_image_segments(report)
    blocks: list[Block] = []

    for seg_idx, seg in enumerate(segments):
        if seg.kind in ("figure", "mosaic"):
            # Hash on `src` list rather than caption so a caption-only edit
            # doesn't reset the block's decision to pending (caption edits are
            # the expected in-place change for figures / mosaics).
            hash_basis = "|".join(f["src"] for f in seg.figures)
            h = _hash_content(hash_basis)
            blocks.append(
                Block(
                    block_id=h,
                    content_hash=h,
                    position={"segment_idx": seg_idx, "block_idx": 0},
                    kind=seg.kind,
                    content=seg.content,
                    figures=list(seg.figures),
                )
            )
        else:
            for block_idx, (kind, content) in enumerate(_split_text_segment(seg.content)):
                h = _hash_content(content)
                blocks.append(
                    Block(
                        block_id=h,
                        content_hash=h,
                        position={"segment_idx": seg_idx, "block_idx": block_idx},
                        kind=kind,
                        content=content,
                    )
                )

    # Deduplicate block_ids by appending position suffix on collisions. Two
    # identical paragraphs in the same paper would otherwise share one decision.
    seen: dict[str, int] = {}
    for b in blocks:
        if b.block_id in seen:
            seen[b.block_id] += 1
            b.block_id = f"{b.content_hash}-{seen[b.content_hash]}"
        else:
            seen[b.block_id] = 0
    return blocks


def _renumber_citations(report: str) -> str:
    """Number the cited references 1..M by first use, in the text and in the list.

    An entry keeps its line apart from the number: access date, authors and
    journal were established by the research run, not by this edit.
    Raises ValueError when the list cannot be read completely, because its
    entries could then no longer be told apart.
    """
    refs_start = _find_references_heading(report)
    if refs_start is None:
        raise ValueError("no ## References heading")

    # One id per listed number. Two entries may share a link or a DOI.
    numbers: dict[str, int] = {}
    entries: dict[str, str] = {}
    for line in report[refs_start:].splitlines()[1:]:
        if not line.strip():
            continue
        parsed = parse_references_section(line)
        if not parsed:
            raise ValueError("unreadable entry in the references list")
        num = parsed[0]["num"]
        sid = f"ref_{num}"
        if sid in numbers:
            raise ValueError(f"the references list has [{num}] twice")
        numbers[sid] = num
        entries[sid] = line.strip().partition("]")[2]
    if not numbers:
        raise ValueError("empty references list")

    # Grouped markers are invisible to the renumbering and would keep old numbers.
    body, _groups = normalize_grouped_markers(report[:refs_start].rstrip())
    body, final = finalize_references(body, numbers, CitationRegistry())
    if not final:
        return body
    refs_md = "\n".join(f"[{num}]{entries[sid]}" for sid, num in final.items())
    return f"{body}\n\n## References\n\n{refs_md}"


def renumber_and_audit_report(report: str) -> tuple[str, dict[str, Any]]:
    """Renumber citations contiguously and audit the paper as the publish gate does.

    A references list that cannot be read keeps the report as it is, so unusual
    markdown can't block a save or lose an entry. The audit names the problem.
    Used by both `PATCH /research/{id}` (full-doc edit) and
    `PATCH /research/{id}/section` (through `apply_block_edit`).
    """
    try:
        report = _renumber_citations(report)
    except ValueError as exc:
        logger.warning("Citation renumber failed (%s); storing verbatim", exc)
    return report, validate_paper_artifact(report)


def _outer_whitespace(content: str) -> tuple[str, str]:
    """The gaps a block carries before and after its text."""
    text = content.strip()
    lead = content[: len(content) - len(content.lstrip())] if text else ""
    return lead, content[len(lead) + len(text) :]


def _end_with_blank_line(content: str) -> str:
    """Keep the next block apart. A blank line that is already there stays as it is."""
    _lead, gap = _outer_whitespace(content)
    return content if gap.count("\n") > 1 else content.rstrip() + "\n\n"


def _adjoin(first: Block, second: Block) -> bool:
    """Neighbours in one text segment. An image may sit inside its line of text."""
    return first.position["segment_idx"] == second.position["segment_idx"]


@dataclass
class BlockEdit:
    """A report after one block edit and its citation audit."""

    report: str
    audit: dict[str, Any]
    # The first block of the edit as the report holds it now. None when the text
    # joined a neighbour (two lists read as one): nobody reviewed that block yet.
    block: Block | None


def apply_block_edit(report: str, block_id: str, new_content: str) -> BlockEdit | None:
    """Replace one block's text in `report`, then renumber and audit citations.

    Returns None if the block_id isn't found. The editor sends text without its
    outer whitespace, so the gaps around the block come from the report. They
    grow to a blank line where the edited text would otherwise run into the
    neighbouring block.
    """
    blocks = split_paper_into_blocks(report)
    target_idx = next((i for i, b in enumerate(blocks) if b.block_id == block_id), None)
    if target_idx is None:
        return None
    target = blocks[target_idx]
    before = [b.content for b in blocks[:target_idx]]
    after = [b.content for b in blocks[target_idx + 1 :]]
    if before and _adjoin(blocks[target_idx - 1], target):
        before[-1] = _end_with_blank_line(before[-1])
    lead, gap = _outer_whitespace(target.content)
    text = new_content.strip()
    edited = lead + text + gap
    if after and _adjoin(target, blocks[target_idx + 1]):
        edited = _end_with_blank_line(edited)
    spliced = "".join([*before, edited, *after])
    audited, audit = renumber_and_audit_report(spliced)

    # Renumbering changes citation numbers, not the order of the body's blocks.
    start = len("".join(before)) + len(lead)
    offset = 0
    block = None
    for i, candidate in enumerate(split_paper_into_blocks(spliced)):
        candidate_lead, candidate_gap = _outer_whitespace(candidate.content)
        end = offset + len(candidate.content)
        if offset + len(candidate_lead) == start and end - len(candidate_gap) <= start + len(text):
            block = split_paper_into_blocks(audited)[i]
            break
        offset = end
    return BlockEdit(report=audited, audit=audit, block=block)


def find_block_by_id(
    report: str,
    hero_image: dict[str, Any] | None,
    block_id: str,
) -> dict[str, Any] | None:
    """Look up a block's canonical metadata by block_id.

    Returns a dict with `block_id`, `content_hash`, `position`, `kind` (and for
    the hero, the hero image payload). The server uses this to validate PATCH
    requests — a block_id the splitter doesn't currently produce is rejected
    so stale or invented ids can't accumulate decisions.
    """
    if block_id == "hero":
        if hero_image and hero_image.get("src"):
            return {
                "block_id": "hero",
                "content_hash": "hero",
                "position": {"segment_idx": -1, "block_idx": 0},
                "kind": "hero",
                "content": hero_image.get("caption") or "",
            }
        return None
    for b in split_paper_into_blocks(report):
        if b.block_id == block_id:
            return b.to_dict()
    return None


def approvals_version(section_approvals: dict[str, Any] | None) -> int:
    """The reviewed version a decision or a publication must name. No review yet is 0."""
    return int((section_approvals or {}).get("version") or 0)


def upsert_decision(
    section_approvals: dict[str, Any] | None,
    block_meta: dict[str, Any] | None,
    state: str,
    decided_by: str,
    decided_at: str,
    edited_content: str | None = None,
    replaced_id: str | None = None,
) -> dict[str, Any]:
    """Insert or replace a decision for one block. Returns the new approvals dict.

    An edit gives its block a new id. `replaced_id` is the former one: its
    decision goes with the old text, or an identical paragraph would inherit it.
    Without `block_meta` (the edit joined a neighbour) no block is decided.

    Decisions are stored as an ordered list (not a dict) so orphaned entries
    from past content stay visible for debugging. The version is incremented
    on every write — the PATCH handler's `expected_version` check uses it for
    optimistic concurrency.
    """
    current = dict(section_approvals or {})
    superseded = {replaced_id, block_meta["block_id"] if block_meta else None}
    decisions = [d for d in current.get("decisions") or [] if d.get("block_id") not in superseded]
    if block_meta:
        decisions.append(
            {
                "block_id": block_meta["block_id"],
                "content_hash": block_meta["content_hash"],
                "position": block_meta["position"],
                "kind": block_meta["kind"],
                "state": state,
                "decided_by": decided_by,
                "decided_at": decided_at,
                "edited_content": edited_content,
            }
        )
    current["version"] = approvals_version(section_approvals) + 1
    current["decisions"] = decisions
    return current


def _decisions_by_id(approvals: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Review and publication must match the same unique block, including duplicates."""
    return {d["block_id"]: d for d in approvals.get("decisions") or [] if d.get("block_id")}


def compute_published_paper(
    report: str,
    hero_image: dict[str, Any] | None,
    section_approvals: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble the publishable view of a paper from block-level decisions.

    Returns a dict:

        {
          "published_report":     str,            # body with rejected blocks removed
          "published_block_ids":  list[str],      # block ids that landed in the report
          "published_hero_image": dict | None,    # hero after decisions; None = rejected
          "pending_block_ids":    list[str],      # blocks still awaiting a decision
        }

    The References section (the `## References` heading and everything after)
    is auto-approved server-side — the reviewer cannot reject individual
    reference entries and those blocks are always included verbatim.

    `pending_block_ids` is the publish gate: the publish endpoint 409s when
    this list is non-empty.
    """
    decisions_by_id = _decisions_by_id(section_approvals or {})

    blocks = split_paper_into_blocks(report)

    # Find the index of the `## References` heading block. All blocks at or
    # after this index are part of the References section → auto-approved.
    refs_index: int | None = None
    for i, b in enumerate(blocks):
        if b.kind == "heading" and b.content.lstrip().lower().startswith("## references"):
            refs_index = i
            break

    parts: list[str] = []
    published_ids: list[str] = []
    pending_ids: list[str] = []

    for i, b in enumerate(blocks):
        is_references = refs_index is not None and i >= refs_index
        decision = decisions_by_id.get(b.block_id)

        if is_references:
            parts.append(b.content)
            published_ids.append(b.block_id)
            continue

        if decision is None:
            pending_ids.append(b.block_id)
            # Fall through with original content so dry_run output is still
            # readable; publish handler 409s on pending_ids being non-empty.
            parts.append(b.content)
            continue

        if decision.get("state") == "rejected":
            # The gap before a removed block still separates its neighbours.
            if parts and _adjoin(blocks[i - 1], b):
                parts[-1] = _end_with_blank_line(parts[-1])
            else:
                parts.append(_outer_whitespace(b.content)[0])
            continue
        # approved or edited: an edit is already part of the report.
        parts.append(b.content)
        published_ids.append(b.block_id)

    # Hero image — its decision lives under block_id "hero".
    published_hero: dict[str, Any] | None = None
    if hero_image and hero_image.get("src"):
        hero_decision = decisions_by_id.get("hero")
        if hero_decision is None:
            pending_ids.append("hero")
            published_hero = hero_image
        else:
            hstate = hero_decision.get("state")
            if hstate == "rejected":
                published_hero = None
            elif hstate == "edited":
                updated = dict(hero_image)
                if hero_decision.get("edited_content") is not None:
                    updated["caption"] = hero_decision["edited_content"]
                published_hero = updated
            else:
                published_hero = hero_image

    return {
        "published_report": "".join(parts),
        "published_block_ids": published_ids,
        "published_hero_image": published_hero,
        "pending_block_ids": pending_ids,
    }


def build_block_list_response(
    report: str,
    section_approvals: dict[str, Any] | None,
    hero_image: dict[str, Any] | None,
) -> dict[str, Any]:
    """Assemble the `GET /theo/research/{id}/blocks` response payload.

    Merge decisions by the same block IDs the publish gate uses.
    """
    decisions_by_id = _decisions_by_id(section_approvals or {})

    blocks: list[dict[str, Any]] = []

    # Hero image becomes block id "hero" if present. We don't merge it into
    # segments because it lives in `result_json.hero_image`, not the report body.
    if hero_image and hero_image.get("src"):
        hero_decision = decisions_by_id.get("hero")
        blocks.append(
            {
                "block_id": "hero",
                "content_hash": "hero",
                "position": {"segment_idx": -1, "block_idx": 0},
                "kind": "hero",
                "content": hero_image.get("caption") or "",
                "hero": {
                    "src": hero_image.get("src"),
                    "caption": hero_image.get("caption") or "",
                    "sourceUrl": hero_image.get("sourceUrl") or hero_image.get("source_url") or "",
                    "title": hero_image.get("title") or "",
                },
                "state": (hero_decision or {}).get("state", "pending"),
                "decided_by": (hero_decision or {}).get("decided_by"),
                "decided_at": (hero_decision or {}).get("decided_at"),
                "edited_content": (hero_decision or {}).get("edited_content"),
            }
        )

    for b in split_paper_into_blocks(report):
        decision = decisions_by_id.get(b.block_id)
        payload = b.to_dict()
        payload["state"] = (decision or {}).get("state", "pending")
        payload["decided_by"] = (decision or {}).get("decided_by")
        payload["decided_at"] = (decision or {}).get("decided_at")
        # The report holds the edit. The decision's own copy is review history.
        payload["edited_content"] = b.content if payload["state"] == "edited" else None
        blocks.append(payload)

    return {"version": approvals_version(section_approvals), "blocks": blocks}
