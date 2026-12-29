"""Shared publish sequence for Theo papers written in a Claude session (spec 2.6, 2.7).

Theo researches on the VPS and stops at a dossier (status 'researched'). A
Claude session writes, checks and publishes the paper through
`python -m pipeline.lyra.theo_publish` inside the API container; this module is
the sequence that CLI runs. It lives under pipeline/ so the CLI and
api/routes/theo.py (the manual founder route) share one slug rule and one
side-effect sequence: pipeline must not import api.

Nothing here repairs a paper. Every gate either passes or reports what is wrong;
the local check (pipeline/studio/paper) is the only place a paper gets fixed.

Module-level imports stay light (no pipeline.indexnow, no DB models, no
markdown/nh3): stream B's paper renderer imports normalize_anchor_text from
here, and the Lyra image (no markdown, no nh3) must be able to import it.
"""

from __future__ import annotations

import html
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Engine, text

from pipeline.lyra.coherence_pass import undefined_title_terms
from pipeline.lyra.quality_gate import recompute_quality_passed
from pipeline.lyra.theo_citations import (
    _is_non_prose_block,
    _split_prose_into_paragraphs,
    split_artifact,
    validate_paper_artifact,
)

# ---------------------------------------------------------------------------
# Evidence anchors (contract C9, shared with the paper page)
# ---------------------------------------------------------------------------

#: An evidence id: "ev-" plus at least two ASCII digits ("ev-03", "ev-117"; \d
#: would also take other Unicode digits, which the frontend copy refuses).
#: Always applied with fullmatch: "$" in re.match also accepts a trailing
#: newline. The one definition: the paper page (pipeline.research_html_renderer)
#: and the studio (pipeline.studio) import it, the frontend's PAPER_HASH_RE
#: copies it.
EVIDENCE_ID_RE = re.compile(r"ev-[0-9]{2,}")

#: A YouTube video id: 11 characters of [A-Za-z0-9_-]. Always applied with
#: fullmatch, like EVIDENCE_ID_RE. The one definition: the video gate
#: (check_video_shape) and archive completion (youtube_video_id) here, the
#: paper page (stream B's parse_videos) and the studio (stream C's publish
#: step and ledger) import it.
YOUTUBE_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")

#: Shortest normalised anchor text accepted. Shorter openings ("The site")
#: match many paragraphs and say nothing about which one is meant.
MIN_ANCHOR_CHARS = 20

_TYPOGRAPHY = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "′": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "‟": '"',
        "″": '"',
        "«": '"',
        "»": '"',
        "‒": "-",
        "–": "-",
        "—": "-",
        "―": "-",
        "−": "-",
    }
)
_MD_ESCAPE_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!])")
_AUTOLINK_RE = re.compile(r"<(https?://[^>\s]+)>")
_MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_CITATION_MARKER_RE = re.compile(r"\[(?:\d+(?:\s*[,-]\s*\d+)*|S:[^\]\s]+)\]")
_DASH_RUN_RE = re.compile(r"-{2,}")
_EDGE_UNDERSCORE_RE = re.compile(r"(?<!\w)_+|_+(?!\w)")
#: A space that only a stripped marker left behind: "... literary import [27]."
#: normalises to "literary import ." with a space in front of the full stop, and an
#: anchor written on the house form ("... literary import.") then matches no paragraph.
#: Removing apparatus must not change the prose it stands in, so the space goes with it.
#: This can only add matches, never remove one: both sides of every comparison are
#: normalised by this same function.
_APERTURE_RE = re.compile(r"([(\[{'\u2018\u201c])\s+|\s+([,;:.!?\u2026])")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_anchor_text(text: str) -> str:
    """Fold paragraph text so markdown source and rendered HTML text compare equal.

    The matching rule shared with the paper page (contract C9): an evidence
    entry anchors to the paragraph whose normalised text STARTS WITH its
    normalised anchor_text. Apply this to the markdown paragraph here and to
    the paragraph's text content (tags stripped, entities unescaped) on the page.

    Steps, in order: HTML entities decoded ("&amp;" in the markdown is "&" on
    the page); curly and angle quotes, primes to straight ones, the dash family
    and minus to "-" (before NFKC, which would split a double prime in two);
    Unicode NFKC (an ellipsis becomes "...", a no-break space a space); markdown
    backslash escapes dropped; autolinks <https://...> to their URL; markdown
    links and images to their text; citation markers [N], [N, M], [N-M] and
    draft markers [S:<id>] removed, and with them the space a marker standing
    between a word and its full stop would leave behind ("import [27]." reads as
    "import."); runs of "-" folded to one ("--" is what the renderer turns into
    an en dash); emphasis markers * and ` removed, _ removed at word edges;
    whitespace folded to single spaces; stripped; case-folded.
    """
    folded = unicodedata.normalize("NFKC", html.unescape(text).translate(_TYPOGRAPHY))
    folded = _MD_ESCAPE_RE.sub(r"\1", folded)
    folded = _AUTOLINK_RE.sub(r"\1", folded)
    folded = _MD_LINK_RE.sub(r"\1", folded)
    folded = _CITATION_MARKER_RE.sub(" ", folded)
    folded = _APERTURE_RE.sub(lambda m: (m.group(1) or "") + (m.group(2) or ""), folded)
    folded = _DASH_RUN_RE.sub("-", folded)
    folded = folded.replace("*", "").replace("`", "")
    folded = _EDGE_UNDERSCORE_RE.sub("", folded)
    return _WHITESPACE_RE.sub(" ", folded).strip().casefold()


def report_paragraphs(report: str) -> list[str]:
    """The prose paragraphs of a paper, in reading order.

    Blocks are split on a blank line, as the artifact gate splits them
    (theo_citations). Headings, image blocks, italic captions, [Source]( trailers
    and lone links are not paragraphs; nothing from the References heading on is.
    """
    prose, _heading, _refs = split_artifact(report.replace("\r\n", "\n"))
    return [
        block
        for _section, block in _split_prose_into_paragraphs(prose)
        if not _is_non_prose_block(block)
    ]


def resolve_evidence_anchors(report: str, evidence: list[dict]) -> tuple[dict[str, int], list[str]]:
    """Map each evidence id to the index (in report_paragraphs) of the paragraph it anchors to.

    Returns (resolved, issues). An entry resolves only when exactly one
    paragraph's normalised text starts with its normalised anchor_text. Entries
    must already carry string `id` and `anchor_text` (check_evidence validates
    the shape first).
    """
    normalized = [normalize_anchor_text(p) for p in report_paragraphs(report)]
    resolved: dict[str, int] = {}
    issues: list[str] = []
    for entry in evidence:
        ev_id = entry["id"]
        anchor = normalize_anchor_text(entry["anchor_text"])
        if len(anchor) < MIN_ANCHOR_CHARS:
            issues.append(
                f"{ev_id}: anchor_text shorter than {MIN_ANCHOR_CHARS} characters after normalisation"
            )
            continue
        hits = [index for index, para in enumerate(normalized) if para.startswith(anchor)]
        if len(hits) != 1:
            issues.append(f"{ev_id}: anchor_text matches {len(hits)} paragraphs (needs exactly 1)")
            continue
        resolved[ev_id] = hits[0]
    return resolved, issues


# ---------------------------------------------------------------------------
# Video poster (contract C6, owner decision 13)
# ---------------------------------------------------------------------------


def poster_web_path(request_id: str, youtube_id: str) -> str:
    """The web path of a registered video's poster: our own studio thumbnail.

    The one definition. theo_publish --register-video accepts a `poster` only
    when it equals this path and the file exists in the paper's folder; the
    paper page (stream B's parse_videos) and the studio (stream C, which
    uploads the chosen thumbnail under this name) import it.
    """
    return f"/data/research-images/{request_id}/video_{youtube_id}.jpg"


def check_evidence_anchors(
    report: str, title: str, evidence: list[dict]
) -> tuple[dict[str, int], list[str]]:
    """Contract C9's one acceptance function: every anchor resolves in the markdown and on the page.

    First among report_paragraphs (resolve_evidence_anchors above); when that
    passes, among the plain <p> of the HTML /research/{slug} serves, through the
    page's own resolver (stream B, pipeline.research_html_renderer). The two
    paragraph sets differ (captions, reference lines, blockquotes, list items),
    so passing one does not imply the other. `resolved` holds report_paragraphs
    indices; a page-side failure is one issue "paper page: <message>". Entries
    must already be well-formed (check_evidence validates the shape first).
    """
    resolved, issues = resolve_evidence_anchors(report, evidence)
    if issues:
        return resolved, issues
    # Imported here: the renderers need markdown and nh3, which the Lyra image
    # lacks, and research_html_renderer imports this module back.
    from pipeline.article_html_renderer import markdown_to_html
    from pipeline.research_html_renderer import PaperPageError, paper_markdown, parse_evidence
    from pipeline.research_html_renderer import resolve_evidence_anchors as resolve_on_page

    try:
        resolve_on_page(markdown_to_html(paper_markdown(report, title)), parse_evidence(evidence))
    except PaperPageError as exc:
        return resolved, [f"paper page: {exc}"]
    return resolved, []


# ---------------------------------------------------------------------------
# Slug
# ---------------------------------------------------------------------------

#: published_by of a Theo paper at its first publish. 'Theo' keeps the
#: Organization author in the page's JSON-LD and the "AI research agent" label
#: (spec 3.7). A full republish keeps the stored published_by (owner decision
#: 19: a founder who published a legacy paper stays credited as publisher).
PUBLISH_AUTHOR = "Theo"


def make_slug(title: str) -> str:
    """URL slug of a paper title (moved unchanged from api/routes/theo.py::_make_slug)."""
    slug = title.lower().strip()
    slug = re.sub(r"[^a-z0-9\s-]", "", slug)
    slug = re.sub(r"[\s-]+", "-", slug).strip("-")
    return slug[:250]


_SLUG_TAKEN_SQL = text("SELECT 1 FROM research_requests WHERE slug = :slug AND id != :id")


def pick_slug(session: Any, title: str, request_id: str) -> str:
    """make_slug(title), suffixed with -<id[:8]> when another paper already holds it."""
    slug = make_slug(title)
    taken = session.execute(_SLUG_TAKEN_SQL, {"slug": slug, "id": request_id}).fetchone()
    return f"{slug}-{request_id[:8]}" if taken else slug


# ---------------------------------------------------------------------------
# Gates. Each returns {"passed": bool, "issues": [str], ...}.
# ---------------------------------------------------------------------------

#: /app/public/data/research-images in the API container (bind mount of the VPS's
#: /var/www/ancientnerds/public/data); the repo root's public/data elsewhere.
RESEARCH_IMAGES_DIR = Path(__file__).resolve().parents[2] / "public" / "data" / "research-images"
#: The directory nginx serves as `/data/`, which is what a web path in a paper
#: resolves against (check_pictures).
SERVED_DATA_DIR = RESEARCH_IMAGES_DIR.parent

#: A citation-registry source id; applied with fullmatch like every id pattern here.
SOURCE_ID_RE = re.compile(r"[0-9a-f]{12}")
WRITER_KEYS = ("model", "tool", "research_model", "published", "human_review")
#: writer.published values the page's disclosure line knows (stream B's parse_writer).
WRITER_PUBLISHED = ("automatic", "manual")
MAX_TITLE_CHARS = 200
MAX_CARD_CHARS = 600

_IMAGE_REF_RE = re.compile(r"/data/research-images/[^\s)\"'<>]+")
_IMAGE_PATH_RE = re.compile(
    r"/data/research-images/(?P<rid>[^/]+)/(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)"
)
_EVIDENCE_KEYS = frozenset(
    {"id", "anchor_text", "claim", "source_ids", "quote", "quote_source_id", "verdict"}
)
_RESULT_REQUIRED: dict[str, type] = {
    "title": str,
    "card_description": str,
    "report": str,
    "published_report": str,
    "probative_images": list,
    "published_block_ids": list,
    "quality_score": dict,
    "evidence": list,
    "corrections": list,
}
_RESULT_NULLABLE_DICTS = ("hero_image", "published_hero_image")
#: `sentence_evidence` is the audit artefact the studio builds for every paper
#: (`studio.paper.evidence_card.build_evidence_card`): per cited sentence, the
#: reference numbers of its paragraph and the quote `claim_support.locate_support`
#: found for it in that reference's fetched text, with character offsets. It is
#: stored so a reader of `result_json` can check which source supports which
#: sentence without redoing the research. It changes nothing about the page: the
#: markers stay paragraph-level (1,136 of 1,136 references cited, 0 of 853
#: paragraphs uncited in the 31-paper corpus) and the rendered report is
#: byte-identical with and without it.
_RESULT_OPTIONAL = frozenset({"audit", "writer", "sentence_evidence"})


def _gate(issues: list[str], **extra: Any) -> dict:
    return {"passed": not issues, "issues": issues, **extra}


def check_writer(writer: Any) -> list[str]:
    """Issues with a writer object (contract C4 `writer`)."""
    if not isinstance(writer, dict):
        return ["writer must be an object"]
    issues = [f"writer.{key} missing" for key in WRITER_KEYS if key not in writer]
    for key in ("model", "tool", "research_model"):
        if key in writer and not (isinstance(writer[key], str) and writer[key].strip()):
            issues.append(f"writer.{key} must be a non-empty string")
    if "published" in writer and writer["published"] not in WRITER_PUBLISHED:
        issues.append("writer.published must be 'automatic' or 'manual'")
    if "human_review" in writer and not isinstance(writer["human_review"], bool):
        issues.append("writer.human_review must be true or false")
    unknown = sorted(set(writer) - set(WRITER_KEYS))
    if unknown:
        issues.append(f"writer has unknown keys: {unknown}")
    return issues


def _result_issues(result: dict, writer: Any, *, republish: bool) -> list[str]:
    """Issues with a C4 `result`; the caller checks `writer` itself.

    result.corrections must be [] for a first publish and for a full republish
    through --correct alike (C5): the server owns the published log, which a
    republish keeps and extends by corrections_append. `republish` only picks
    the hint of that issue.
    """
    issues: list[str] = []
    for key, kind in _RESULT_REQUIRED.items():
        if not isinstance(result.get(key), kind):
            issues.append(f"result.{key} must be a {kind.__name__}")
    for key in _RESULT_NULLABLE_DICTS:
        if key not in result:
            issues.append(f"result.{key} missing (null when the paper has no hero image)")
        elif result[key] is not None and not isinstance(result[key], dict):
            issues.append(f"result.{key} must be an object or null")
    unknown = sorted(
        set(result) - set(_RESULT_REQUIRED) - set(_RESULT_NULLABLE_DICTS) - _RESULT_OPTIONAL
    )
    if unknown:
        issues.append(f"result has unknown keys: {unknown}")
    if issues:
        return issues
    title = result["title"].strip()
    if not title or "\n" in title or len(title) > MAX_TITLE_CHARS:
        issues.append(f"result.title must be one line of 1-{MAX_TITLE_CHARS} characters")
    elif not make_slug(title):
        issues.append("result.title yields an empty slug")
    card = result["card_description"].strip()
    if not card or len(card) > MAX_CARD_CHARS:
        issues.append(f"result.card_description must be 1-{MAX_CARD_CHARS} characters")
    if result["published_block_ids"]:
        issues.append("result.published_block_ids must be [] (no block review on this path)")
    if result["corrections"]:
        issues.append(
            "result.corrections must be []: the published log is kept and grows only through corrections_append"
            if republish
            else "result.corrections must be [] at first publish (use --correct afterwards)"
        )
    if not result["evidence"]:
        issues.append("result.evidence is empty: every paper carries evidence entries")
    if "writer" in result and result["writer"] != writer:
        issues.append("result.writer differs from the bundle's writer")
    if not isinstance(result["quality_score"].get("audit_gate_failures"), dict):
        issues.append("result.quality_score.audit_gate_failures missing")
    return issues


def check_publish_shape(result: dict, writer: Any) -> dict:
    """Every key the published paper needs, with the right type, and nothing else."""
    return _gate(check_writer(writer) + _result_issues(result, writer, republish=False))


def check_snapshot(result: dict) -> dict:
    """Spec 2.6.3: every reader (page, TTS, Qdrant, curator) sees the same text and hero."""
    issues = []
    if result["report"] != result["published_report"]:
        issues.append("report and published_report differ: every reader must see the same text")
    if result["hero_image"] != result["published_hero_image"]:
        issues.append("hero_image and published_hero_image differ")
    return _gate(issues)


def check_artifact(report: str) -> tuple[dict, dict]:
    """validate_paper_artifact on the exact text being published: (gate, audit). No repair."""
    audit = validate_paper_artifact(report)
    return _gate(list(audit["issues"])[:20]), audit


def check_quality(
    quality_score: dict, audit: dict, *, title: str, report: str, require_stored_passed: bool
) -> dict:
    """recompute_quality_passed against the fresh audit; for a first publish also the stored verdict.

    A correction recomputes only: the stored `passed` predates the corrected text
    and cannot be refreshed (the 2026-08-31 lesson in quality_gate.py). The title
    terms are recomputed from `title` and the whole gated `report` like the audit
    (coherence_pass.undefined_title_terms, D60): the rule the stored counts were
    made with, so the recompute holds a paper only where its text no longer
    carries a term. The gate names the missing ones.
    """
    stored = quality_score.get("passed") is True
    missing = undefined_title_terms(title, report)
    recomputed = recompute_quality_passed(quality_score, audit, undefined_title_terms=len(missing))
    issues = []
    if require_stored_passed and not stored:
        issues.append("quality_score.passed is not true")
    if not recomputed:
        issues.append("recompute_quality_passed rejects the paper against the fresh audit")
    return _gate(
        issues,
        stored_passed=stored,
        recomputed_passed=recomputed,
        undefined_title_terms=missing,
    )


def check_evidence(report: str, title: str, evidence: list) -> dict:
    """Every entry well-formed and 'supported'; every anchor on exactly one paragraph
    of the markdown and of the served page (C9, check_evidence_anchors).

    The one validator of publishable evidence: stream C's local check calls it
    and takes its issues unchanged (C9).
    """
    issues = evidence_shape_issues(evidence)
    if issues:
        return _gate(issues, resolved={})
    resolved, anchor_issues = check_evidence_anchors(report, title, evidence)
    return _gate(anchor_issues, resolved=resolved)


def evidence_shape_issues(evidence: list) -> list[str]:
    """What check_evidence reports before it resolves any anchor (contract C9).

    Exactly the seven keys, an EVIDENCE_ID_RE id used once, non-empty
    anchor_text, claim and quote, 12-hex source_ids with quote_source_id among
    them, and verdict 'supported'. Stream C runs its dossier checks only when
    every issue check_evidence reports starts with 'paper page: ' (this list
    empty and every markdown anchor resolved).
    """
    issues: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(evidence):
        if not isinstance(entry, dict):
            issues.append(f"evidence[{index}]: must be an object")
            continue
        label = entry["id"] if isinstance(entry.get("id"), str) else f"evidence[{index}]"
        missing = sorted(_EVIDENCE_KEYS - set(entry))
        unknown = sorted(set(entry) - _EVIDENCE_KEYS)
        if missing:
            issues.append(f"{label}: missing {missing}")
        if unknown:
            issues.append(f"{label}: unknown keys {unknown}")
        if missing:
            continue
        if not isinstance(entry["id"], str) or not EVIDENCE_ID_RE.fullmatch(entry["id"]):
            issues.append(f"{label}: id must look like ev-NN")
        elif entry["id"] in seen:
            issues.append(f"{label}: duplicate id")
        else:
            seen.add(entry["id"])
        for key in ("anchor_text", "claim", "quote"):
            if not (isinstance(entry[key], str) and entry[key].strip()):
                issues.append(f"{label}: {key} must be a non-empty string")
        source_ids = entry["source_ids"]
        if not (
            isinstance(source_ids, list)
            and source_ids
            and all(isinstance(s, str) and SOURCE_ID_RE.fullmatch(s) for s in source_ids)
        ):
            issues.append(f"{label}: source_ids must be a non-empty list of 12-hex source ids")
        elif entry["quote_source_id"] not in source_ids:
            issues.append(f"{label}: quote_source_id is not one of source_ids")
        if entry["verdict"] != "supported":
            issues.append(
                f"{label}: verdict is {entry['verdict']!r}; only 'supported' may be published"
            )
    return issues


def referenced_images(
    report: str, probative_images: list, hero_image: dict | None
) -> tuple[list[str], list[str]]:
    """(web paths the paper references, issues about entries that carry none)."""
    paths = list(_IMAGE_REF_RE.findall(report))
    issues: list[str] = []
    for index, entry in enumerate(probative_images):
        web_path = entry.get("web_path") if isinstance(entry, dict) else None
        if not isinstance(web_path, str):
            issues.append(f"probative_images[{index}] has no web_path")
            continue
        paths.append(web_path)
    if hero_image is not None:
        if isinstance(hero_image.get("src"), str):
            paths.append(hero_image["src"])
        else:
            issues.append("hero_image has no src")
        if isinstance(hero_image.get("web_path"), str):
            paths.append(hero_image["web_path"])
    return list(dict.fromkeys(paths)), issues


def check_images(
    request_id: str,
    report: str,
    probative_images: list,
    hero_image: dict | None,
    *,
    images_root: Path,
) -> dict:
    """Every referenced image is a file in research-images/<request_id>/ (uploaded before the dry run)."""
    paths, issues = referenced_images(report, probative_images, hero_image)
    missing: list[str] = []
    foreign: list[str] = []
    for path in paths:
        match = _IMAGE_PATH_RE.fullmatch(path)
        if match is None:
            issues.append(f"not a research-images path: {path}")
            continue
        if match["rid"] != request_id:
            foreign.append(path)
            continue
        if not (images_root / request_id / match["name"]).is_file():
            missing.append(path)
    if foreign:
        issues.append(f"{len(foreign)} image(s) belong to another paper's folder")
    if missing:
        issues.append(f"{len(missing)} image(s) missing under research-images/{request_id}/")
    return _gate(issues, checked=len(paths), missing=missing, foreign=foreign)


#: The class-G rules the publish gate adds on top of the studio's own image gate
#: (`studio.paper.gates.gate_images`, which already refuses a missing licence,
#: source URL, attribution or caption, and a file missing from images/selected/).
#: What is left is what a *published* page can still get wrong by itself: a
#: picture nobody opened (`verified:no` in the stored alt text - the report:
#: "must mean nobody has looked, and must never ship"), a credit without a
#: picture (cargo-cults shipped 8 credits for 7 pictures), one picture credited
#: twice, and a reference the site does not serve (7 of the 511 references in
#: the 31-paper corpus answer 404, all 7 in one paper).
_PUBLISH_IMAGE_RULES = frozenset(
    {"unverified", "not_served", "credit_picture_mismatch", "duplicate_credit"}
)


def check_pictures(
    request_id: str, report: str, probative_images: list, *, served_root: Path
) -> dict:
    """The picture rules of docs/reports/theo-paper-defects-2026-10-04.md section G.

    `served_root` is the directory the site serves as `/data/`: every web path
    has to exist under it, because a reference the site cannot answer is a
    defect on the page, not a cosmetic one.
    """
    from pipeline.lyra import theo_image_gate

    figures = theo_image_gate.parse_figures(report)
    issues = [
        issue
        for issue in theo_image_gate.check_image_report(
            report, probative_images, request_id=request_id, served_root=served_root
        )
        if issue.rule in _PUBLISH_IMAGE_RULES
    ]
    return _gate(
        [f"{issue.rule}: {issue.detail}" for issue in issues],
        figures=len(figures),
        rules=sorted({issue.rule for issue in issues}),
    )


def check_publish_status(status: str, is_public: bool, *, dry_run: bool) -> dict:
    """Publish needs a 'researched' or 'completed' row; --apply also needs it not public.

    A dry run on a public row passes (it answers "would this content pass") but
    reports apply_allowed=false: a public paper changes only through --correct.
    """
    eligible = status in ("researched", "completed")
    apply_allowed = eligible and not is_public
    issues = []
    if not eligible:
        issues.append(f"status is {status!r}; publish needs 'researched' or 'completed'")
    if is_public and not dry_run:
        issues.append("the paper is already public: --apply is refused, use --correct")
    return {
        "passed": not issues,
        "issues": issues,
        "status": status,
        "is_public": bool(is_public),
        "apply_allowed": apply_allowed,
    }


def check_page(request_id: str, stored: dict) -> dict:
    """The paper page's own validators on exactly the result_json about to be stored.

    pipeline.research_html_renderer.paper_extras raises PaperPageError (an HTTP
    500 on /research/{slug} and /api/v1/research/{slug}) for evidence,
    corrections, videos or a writer record it cannot render. The gates above
    check the same rules, so a failure here means gate and page disagree. The
    page-side anchor resolution runs in the evidence gate (check_evidence_anchors).
    The four keys are optional in result_json (legacy papers have none), which
    is why they are read with .get: absent is what the page's jsonb columns see.
    """
    from pipeline.research_html_renderer import PaperPageError, paper_extras

    row = SimpleNamespace(
        id=request_id,
        evidence=stored.get("evidence"),
        videos=stored.get("videos"),
        corrections=stored.get("corrections"),
        writer=stored.get("writer"),
    )
    try:
        paper_extras(row)
    except PaperPageError as exc:
        return _gate([str(exc)])
    return _gate([])


# ---------------------------------------------------------------------------
# Outcome, errors, row access, journal
# ---------------------------------------------------------------------------


class PublishInputError(ValueError):
    """The input or its target row cannot be processed at all (CLI exit 2)."""


class PublishConflictError(RuntimeError):
    """The row changed between read and write; nothing was committed (CLI exit 3)."""


class PublishVerificationError(RuntimeError):
    """Committed, but the re-read row differs from what was written (CLI exit 4)."""


@dataclass
class PublishOutcome:
    """What every theo_publish mode prints (contract C8)."""

    ok: bool
    action: str
    request_id: str
    dry_run: bool
    slug: str | None = None
    url: str | None = None
    gates: dict[str, dict] = field(default_factory=dict)
    side_effects: dict[str, dict] = field(default_factory=dict)
    journal_id: int | None = None
    #: True when this exact input (the bundle's sha256) is the paper's newest
    #: journal row and the paper is public, so its effect is already the stored
    #: state and nothing was written again (rule 7; see _already_applied).
    already_applied: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


_ROW_SQL = text("""
    SELECT id::text AS id, status, is_public, slug, question, user_id,
           published_by, published_at, result_json
    FROM research_requests
    WHERE id = :id
""")
_VERIFY_SQL = text(
    "SELECT status, is_public, slug, published_by, result_json FROM research_requests WHERE id = :id"
)
_JOURNAL_SQL = text("""
    INSERT INTO theo_paper_publications
        (request_id, action, slug, writer, bundle_sha256, gates, side_effects)
    VALUES (CAST(:request_id AS uuid), :action, :slug, CAST(:writer AS jsonb),
            :bundle_sha256, CAST(:gates AS jsonb), NULL)
    RETURNING id
""")
_SIDE_EFFECTS_SQL = text(
    "UPDATE theo_paper_publications SET side_effects = CAST(:side_effects AS jsonb) WHERE id = :id"
)
#: The paper's newest journal row, and only when it carries the action and the
#: exact input bytes of this call (rule 7: writes are idempotent per input
#: hash). Newest-only is what makes the short circuit sound: a correction
#: followed by another one and then re-sent still applies, because the paper is
#: no longer in the first correction's result. Re-sending the same input
#: unchanged -- a retry after a timeout, a re-run of a script, a driver that
#: sends twice -- is a no-op instead of a second journal row and a second copy
#: of its corrections_append entries on the page.
_ALREADY_APPLIED_SQL = text("""
    SELECT id, gates, side_effects, slug
    FROM theo_paper_publications
    WHERE id = (SELECT MAX(id) FROM theo_paper_publications
                WHERE request_id = CAST(:request_id AS uuid))
      AND action = :action
      AND bundle_sha256 = :bundle_sha256
""")
_PUBLISH_SQL = text("""
    UPDATE research_requests
    SET status = 'completed',
        completed_at = NOW(),
        result_json = :result,
        is_public = TRUE,
        published_at = NOW(),
        published_by = :author,
        slug = :slug
    WHERE id = :id AND status IN ('researched', 'completed') AND is_public = FALSE
""")


def _read_row(session: Any, request_id: str) -> Any:
    row = session.execute(_ROW_SQL, {"id": request_id}).fetchone()
    if row is None:
        raise PublishInputError(f"research request {request_id} does not exist")
    return row


def _stored_result(row: Any) -> dict:
    return json.loads(row.result_json) if row.result_json else {}


def _journal(
    session: Any,
    *,
    request_id: str,
    action: str,
    slug: str | None,
    writer: dict,
    bundle_sha256: str,
    gates: dict,
) -> int:
    journal_id = session.execute(
        _JOURNAL_SQL,
        {
            "request_id": request_id,
            "action": action,
            "slug": slug,
            "writer": json.dumps(writer),
            "bundle_sha256": bundle_sha256,
            "gates": json.dumps(gates),
        },
    ).scalar_one()
    return int(journal_id)


def _already_applied(
    session: Any, request_id: str, *, action: str, bundle_sha256: str, dry_run: bool
) -> PublishOutcome | None:
    """The outcome of an input that already committed as this paper's newest write.

    No gate runs and nothing is written: the stored state *is* this input's
    result. That run's recorded gates and side effects are reported instead, so
    a caller can see why it wrote what it wrote -- and, after an exit 4, which
    side effects never ran (they are NULL in that row). A caller that sent the
    same input twice gets exit 0 and the journal id of the first write rather
    than a second write (rule 7).

    The founder route withdraws a paper without a journal row. Its newest input
    is then still in the journal, but no longer in effect: the outcome is a
    refusal (gate `status`), and nothing is published again.
    """
    row = session.execute(
        _ALREADY_APPLIED_SQL,
        {"request_id": request_id, "action": action, "bundle_sha256": bundle_sha256},
    ).fetchone()
    if row is None:
        return None
    # Read after the journal: a first apply that commits during this retry is then
    # seen as public, never as withdrawn.
    paper = _read_row(session, request_id)
    if not paper.is_public:
        return PublishOutcome(
            ok=False,
            action=action,
            request_id=request_id,
            dry_run=dry_run,
            gates={
                "status": _gate(
                    [
                        f"this exact input was applied before (journal row {row.id}) and the paper "
                        "was withdrawn afterwards: nothing was written, the paper stays private"
                    ],
                    status=paper.status,
                    is_public=False,
                    apply_allowed=False,
                )
            },
        )
    from pipeline.indexnow import page_url

    return PublishOutcome(
        ok=True,
        action=action,
        request_id=request_id,
        dry_run=dry_run,
        slug=row.slug,
        url=page_url(f"/research/{row.slug}") if row.slug else None,
        # jsonb columns, read back as the dict psycopg hands over.
        gates=row.gates,
        side_effects=row.side_effects or {},
        journal_id=int(row.id),
        already_applied=True,
    )


def _verify(
    session: Any,
    request_id: str,
    *,
    result: dict,
    slug: str | None,
    published_by: str | None = None,
) -> None:
    """Re-read the committed row; raise when it is not what was written.

    published_by is checked when the write set it (a publish, a full republish).
    """
    row = session.execute(_VERIFY_SQL, {"id": request_id}).fetchone()
    if row is None:
        raise PublishVerificationError(f"{request_id} vanished after the commit")
    problems = []
    if row.status != "completed":
        problems.append(f"status is {row.status!r}")
    if row.is_public is not True:
        problems.append("is_public is not true")
    if row.slug != slug:
        problems.append(f"slug is {row.slug!r}, expected {slug!r}")
    if published_by is not None and row.published_by != published_by:
        problems.append(f"published_by is {row.published_by!r}, expected {published_by!r}")
    if json.loads(row.result_json or "null") != result:
        problems.append("result_json differs from what was written")
    if problems:
        raise PublishVerificationError(
            f"{request_id} was committed but the re-read row differs: " + "; ".join(problems)
        )


def _record_side_effects(session: Any, journal_id: int, effects: dict) -> None:
    session.execute(_SIDE_EFFECTS_SQL, {"id": journal_id, "side_effects": json.dumps(effects)})
    session.commit()


def drop_public_api_cache() -> dict:
    """Drop the public API's cached research responses so a changed paper is served at once.

    GET /api/v1/research/{slug} and the list endpoint cache for minutes in Redis
    (`pubv1:research:*`, api/routes/public_v1.py); the one pattern covers the paper
    key and every list page. Redis is shared by both API containers. Runs in the API
    image only (the CLI and the founder route), so `api.cache` is imported lazily.
    """
    from api.cache import cache_delete_pattern

    return {"ok": True, "dropped": cache_delete_pattern("pubv1:research:*")}


def run_publish_side_effects(
    *,
    request_id: str,
    slug: str,
    title: str,
    paper_text: str,
    author_username: str,
    author_discord_id: str,
    published_at: str,
    reindex: bool,
) -> dict[str, dict]:
    """IndexNow ping, Qdrant index and public API cache drop after the commit (spec 2.6.5); also used by the founder route.

    Failures are returned, not raised: they are journalled and never undo a
    publish. The nightly 03:00 UTC reindex (vector_sync) is the backstop for
    Qdrant; Lyra's submit_recent re-announces papers published in the last 2 h.
    `reindex` deletes the paper's old sections first (a correction may have fewer).
    """
    from pipeline.indexnow import page_url
    from pipeline.indexnow import submit as indexnow_submit
    from pipeline.lyra.theo_research_index import delete_paper, index_paper

    effects: dict[str, dict] = {
        "indexnow": {"ok": indexnow_submit([page_url(f"/research/{slug}"), page_url("/research/")])}
    }
    try:
        if reindex:
            delete_paper(request_id)
        sections = index_paper(
            paper_id=request_id,
            paper_text=paper_text,
            paper_title=title,
            paper_slug=slug,
            author_username=author_username,
            author_discord_id=author_discord_id,
            published_at=published_at,
        )
    except Exception as exc:  # noqa: BLE001 — journalled in side_effects, never undoes the publish (spec 2.6.5)
        effects["qdrant"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    else:
        effects["qdrant"] = {"ok": sections > 0, "sections": sections}
    effects["api_cache"] = drop_public_api_cache()
    return effects


def notify_published(
    request_id: str, title: str, slug: str, url: str, journal_id: int, writer: dict
) -> dict[str, bool]:
    """Tell the owner that Claude published a paper (spec 0: automatic publish, owner notified).

    The thinking_log run_event is always written (log_thinking logs its own
    failure). The Discord embed goes out only while DISCORD_WEBHOOK_URL is set:
    send_discord_webhook returns False otherwise, and owner decision 5 keeps it
    unset for now. The sender is pipeline.utils.notify (api.services.notify only
    re-exports it): pipeline must not import api.
    """
    from pipeline.lyra.thinking_log import log_thinking
    from pipeline.utils.notify import send_discord_webhook

    log_thinking(
        "run_event",
        f"Paper published: {title[:200]}",
        {
            "request_id": request_id,
            "event": "paper_published",
            "slug": slug,
            "url": url,
            "journal_id": journal_id,
            "writer_model": writer["model"],
        },
    )
    sent = send_discord_webhook(
        {
            "embeds": [
                {
                    "title": "Theo paper published (written by Claude)",
                    "description": f"`{request_id}`\n**{title[:200]}**\n{url}",
                    "color": 0x2ECC71,
                }
            ]
        }
    )
    return {"discord": sent}


# ---------------------------------------------------------------------------
# Publish (spec 2.6)
# ---------------------------------------------------------------------------


def check_evidence_retention(
    old_evidence: list, new_evidence: list, old_corrections: list, appended: list
) -> dict:
    """Published evidence ids stay: an id is retired only by a correction naming it.

    A retired id is never reused and never named again, so the correction that
    retired it stays the last entry naming it: the page anchors a retired id
    on that entry (stream B's parse_corrections). Used by publish_paper (a
    paper the founder route unpublished keeps its ids; appended is [] there)
    and by every write that appends to the corrections log, including image patches.
    """
    old_ids = {entry["id"] for entry in old_evidence}
    # The evidence gate names malformed entries. They cannot establish retention.
    new_ids = {
        entry["id"]
        for entry in new_evidence
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    }
    named = {entry["evidence_id"] for entry in appended if entry.get("evidence_id")}
    previously_retired = {
        entry["evidence_id"] for entry in old_corrections if entry.get("evidence_id")
    } - old_ids
    issues = [
        f"{ev} removed without a correction entry naming it"
        for ev in sorted(old_ids - new_ids - named)
    ]
    issues += [
        f"{ev} was retired earlier and may not be reused"
        for ev in sorted(new_ids & previously_retired)
    ]
    issues += [
        f"{ev} was retired earlier; a retired id cannot be named again"
        for ev in sorted(named & previously_retired)
    ]
    issues += [
        f"a correction names {ev}, which this paper never had"
        for ev in sorted(named - old_ids - new_ids - previously_retired)
    ]
    return _gate(issues)


def publish_paper(
    session: Any,
    request_id: str,
    result: dict,
    *,
    author: str = PUBLISH_AUTHOR,
    writer: dict,
    dry_run: bool,
    bundle_sha256: str,
    images_root: Path = RESEARCH_IMAGES_DIR,
    served_root: Path = SERVED_DATA_DIR,
) -> PublishOutcome:
    """Gate, then publish a Claude-written paper in one guarded transaction with its journal row.

    Order: every gate (no repair; the last one runs the page's own validators
    on exactly the result_json about to be stored) -> slug with collision
    handling -> UPDATE guarded on status IN ('researched','completed') AND
    is_public = FALSE plus the journal INSERT, one commit -> re-read and verify
    -> IndexNow + Qdrant -> owner notice; the side effects are recorded in the
    journal row. A dry run stops after the slug. result_json keeps the row's
    `dossier` summary and, for a paper the founder route unpublished, its public
    record: the `corrections` log, the `videos` and every evidence id it had
    (the retention gate, spec 2.7). result.corrections itself must be [].

    A bundle whose sha256 is the paper's newest journal row is not written
    twice: the outcome carries that journal id and `already_applied`
    (rule 7, _already_applied), or refuses it when the paper was withdrawn
    since. Dry runs still report the row's current status so Studio knows
    whether a change would require a correction.
    """
    repeated = _already_applied(
        session, request_id, action="publish", bundle_sha256=bundle_sha256, dry_run=dry_run
    )
    row = _read_row(session, request_id)
    if repeated is not None:
        if dry_run and repeated.already_applied:
            # Studio decides whether to use --correct from this live flag. The
            # journal describes the private row just before the first publish.
            status = check_publish_status(row.status, row.is_public, dry_run=True)
            repeated.gates = {**repeated.gates, "status": status}
            repeated.ok = status["passed"]
        return repeated
    previous = _stored_result(row)
    gates: dict[str, dict] = {
        "status": check_publish_status(row.status, row.is_public, dry_run=dry_run),
        "shape": check_publish_shape(result, writer),
    }
    stored: dict = {}
    if gates["shape"]["passed"]:
        gates["snapshot"] = check_snapshot(result)
        gates["artifact"], audit = check_artifact(result["report"])
        gates["quality"] = check_quality(
            result["quality_score"],
            audit,
            title=result["title"],
            report=result["report"],
            require_stored_passed=True,
        )
        gates["evidence"] = check_evidence(result["report"], result["title"], result["evidence"])
        gates["retention"] = check_evidence_retention(
            previous.get("evidence", []), result["evidence"], previous.get("corrections", []), []
        )
        gates["images"] = check_images(
            request_id,
            result["report"],
            result["probative_images"],
            result["hero_image"],
            images_root=images_root,
        )
        gates["pictures"] = check_pictures(
            request_id,
            result["report"],
            result["probative_images"],
            served_root=served_root,
        )
        stored = {**result, "audit": audit, "writer": writer}
        for key in ("dossier", "corrections", "videos"):
            if key in previous:
                stored[key] = previous[key]
        gates["page"] = check_page(request_id, stored)
    outcome = PublishOutcome(
        ok=all(gate["passed"] for gate in gates.values()),
        action="publish",
        request_id=request_id,
        dry_run=dry_run,
        gates=gates,
    )
    if not gates["shape"]["passed"]:
        return outcome

    from pipeline.indexnow import page_url

    slug = pick_slug(session, result["title"], request_id)
    outcome.slug = slug
    outcome.url = page_url(f"/research/{slug}")
    if dry_run or not outcome.ok:
        return outcome

    updated = session.execute(
        _PUBLISH_SQL,
        {"id": request_id, "result": json.dumps(stored), "author": author, "slug": slug},
    )
    if updated.rowcount != 1:
        session.rollback()
        raise PublishConflictError(
            f"{request_id} changed between read and write (status or is_public); nothing committed"
        )
    outcome.journal_id = _journal(
        session,
        request_id=request_id,
        action="publish",
        slug=slug,
        writer=writer,
        bundle_sha256=bundle_sha256,
        gates=gates,
    )
    session.commit()
    _verify(session, request_id, result=stored, slug=slug, published_by=author)
    outcome.side_effects = {
        **run_publish_side_effects(
            request_id=request_id,
            slug=slug,
            title=result["title"],
            paper_text=stored["published_report"],
            author_username=author,
            author_discord_id=row.user_id,
            published_at=datetime.now(UTC).isoformat(),
            reindex=False,
        ),
        "notify": notify_published(
            request_id, result["title"], slug, outcome.url, outcome.journal_id, writer
        ),
    }
    _record_side_effects(session, outcome.journal_id, outcome.side_effects)
    return outcome


# ---------------------------------------------------------------------------
# Corrections and videos (spec 2.7). Only a completed, public paper changes here.
# ---------------------------------------------------------------------------

_CORRECTION_ENTRY_KEYS = frozenset({"date", "text", "evidence_id"})
#: Every change to a public paper rewrites result_json only: slug, published_at
#: and published_by stay (a full republish included, owner decision 19).
_UPDATE_RESULT_SQL = text("""
    UPDATE research_requests
    SET result_json = :result
    WHERE id = :id AND status = 'completed' AND is_public = TRUE AND result_json = :previous
""")
#: The fresh Theo run a full republish was written from (C5 dossier_request_id)
#: leaves 'researched' in the republish's own transaction.
_CLOSE_DOSSIER_RUN_SQL = text("""
    UPDATE research_requests
    SET status = 'cancelled', error_message = :reason
    WHERE id = :id AND status = 'researched'
""")


def check_live_status(status: str, is_public: bool) -> dict:
    """Corrections and videos apply to a completed, public paper only."""
    issues = []
    if not (status == "completed" and is_public is True):
        issues.append(
            f"the paper must be completed and public (status={status!r}, is_public={is_public})"
        )
    return _gate(issues, status=status, is_public=bool(is_public))


def _correction_entry_issues(entries: Any, *, earliest: date | None, latest: date) -> list[str]:
    """Issues with corrections_append. Dates lie in [earliest, latest]: the page
    turns the newest one into JSON-LD dateModified. earliest is None only while
    the row is not public (the status gate reports that)."""
    if not isinstance(entries, list) or not entries:
        return ["corrections_append must be a non-empty list: every change is logged on the page"]
    issues = []
    for index, entry in enumerate(entries):
        label = f"corrections_append[{index}]"
        if not isinstance(entry, dict):
            issues.append(f"{label} must be an object")
            continue
        unknown = sorted(set(entry) - _CORRECTION_ENTRY_KEYS)
        if unknown:
            issues.append(f"{label} has unknown keys {unknown}")
        day = entry.get("date")
        try:
            parsed = date.fromisoformat(day) if isinstance(day, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.isoformat() != day:
            issues.append(f"{label}.date must be YYYY-MM-DD")
        elif (earliest is not None and parsed < earliest) or parsed > latest:
            issues.append(f"{label}.date must lie between the publication day and today")
        if not (isinstance(entry.get("text"), str) and entry["text"].strip()):
            issues.append(f"{label}.text must be a non-empty string")
        if "evidence_id" in entry and not (
            isinstance(entry["evidence_id"], str) and EVIDENCE_ID_RE.fullmatch(entry["evidence_id"])
        ):
            issues.append(f"{label}.evidence_id must look like ev-NN")
    return issues


def check_correction_shape(correction: dict, *, published_on: date | None, today: date) -> dict:
    """Value types of a correction input (the CLI checked the keys, contract C5).

    A full republish (`result`) is checked like a first publish: result.corrections
    must be [] there too, because the stored log is kept and grows only through
    corrections_append.
    """
    issues = check_writer(correction.get("writer"))
    if "report" in correction and not (
        isinstance(correction["report"], str) and correction["report"].strip()
    ):
        issues.append("report must be a non-empty string when given")
    if "evidence" in correction and not isinstance(correction["evidence"], list):
        issues.append("evidence must be a list when given")
    if "result" in correction:
        issues.extend(
            _result_issues(correction["result"], correction.get("writer"), republish=True)
        )
    issues.extend(_part_shape_issues(correction))
    issues.extend(
        _correction_entry_issues(
            correction.get("corrections_append"), earliest=published_on, latest=today
        )
    )
    return _gate(issues)


# ---------------------------------------------------------------------------
# The small correction kinds (owner decision D60, 2026-10-24). Each changes one
# part of a public paper besides its text, and only within what the paper
# already carries: no new picture (owner 2026-10-20, "no new images"), no
# evidence id reused. A full republish (`result`) replaces every part and
# excludes these keys (the CLI refuses the pair, exit 2).
# ---------------------------------------------------------------------------

#: The optional correction keys of the small kinds (the CLI's C5 envelope lists them).
CORRECTION_PART_KEYS = (
    "evidence_changes",
    "probative_image_changes",
    "hero_image",
    "card_description",
)
_IMAGE_CHANGE_KEYS = frozenset({"verify", "drop"})
_EVIDENCE_CHANGE_KEYS = frozenset({"retire", "add"})
#: What a card never carries: it is plain text on the research index and in the
#: public API's `summary` (the studio's meta gate holds a new paper's card to the
#: same rule).
_CARD_MARKUP = ("[", "](", "#", "*")


def _string_list_issues(value: Any, label: str) -> list[str]:
    """A list of distinct non-empty strings, or the issues saying why not."""
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        return [f"{label} must be a list of non-empty strings"]
    return [f"{label} names {v} twice" for v in sorted({v for v in value if value.count(v) > 1})]


def _image_changes_shape(changes: Any) -> list[str]:
    label = "probative_image_changes"
    if not isinstance(changes, dict):
        return [f"{label} must be an object {{verify?, drop?}}"]
    unknown = sorted(set(changes) - _IMAGE_CHANGE_KEYS)
    issues = [f"{label} has unknown keys {unknown}"] if unknown else []
    for key in sorted(_IMAGE_CHANGE_KEYS & set(changes)):
        issues.extend(_string_list_issues(changes[key], f"{label}.{key}"))
    if issues:
        return issues
    verify, drop = changes.get("verify", []), changes.get("drop", [])
    if not verify and not drop:
        issues.append(f"{label} must name at least one picture to verify or drop")
    issues.extend(f"{label} both verifies and drops {p}" for p in sorted(set(verify) & set(drop)))
    return issues


def _evidence_changes_shape(changes: Any) -> list[str]:
    label = "evidence_changes"
    if not isinstance(changes, dict):
        return [f"{label} must be an object {{retire?, add?}}"]
    unknown = sorted(set(changes) - _EVIDENCE_CHANGE_KEYS)
    issues = [f"{label} has unknown keys {unknown}"] if unknown else []
    retire, add = changes.get("retire", []), changes.get("add", [])
    retire_issues = _string_list_issues(retire, f"{label}.retire")
    if not retire_issues:
        retire_issues = [
            f"{label}.retire: {ev!r} is not an evidence id (ev-NN)"
            for ev in retire
            if not EVIDENCE_ID_RE.fullmatch(ev)
        ]
    issues.extend(retire_issues)
    if not isinstance(add, list):
        issues.append(f"{label}.add must be a list of evidence entries")
    elif not issues and not retire and not add:
        issues.append(f"{label} must retire or add at least one entry")
    return issues


def _card_shape(card: Any) -> list[str]:
    if not (isinstance(card, str) and card.strip()):
        return ["card_description must be a non-empty string"]
    issues = []
    if card != card.strip() or "\n" in card:
        issues.append("card_description must be one line without leading or trailing whitespace")
    if any(token in card for token in _CARD_MARKUP):
        issues.append("card_description must be plain text (no citations, no markdown)")
    return issues


def _part_shape_issues(correction: dict) -> list[str]:
    """Value types of the small kinds' keys (D60); what they name is checked against the row."""
    issues: list[str] = []
    if "evidence_changes" in correction:
        issues.extend(_evidence_changes_shape(correction["evidence_changes"]))
    if "probative_image_changes" in correction:
        issues.extend(_image_changes_shape(correction["probative_image_changes"]))
    if "hero_image" in correction:
        hero = correction["hero_image"]
        if not (
            isinstance(hero, dict)
            and set(hero) == {"web_path"}
            and isinstance(hero["web_path"], str)
            and hero["web_path"].strip()
        ):
            issues.append(
                "hero_image must be {web_path}: the path of a picture the paper already carries"
            )
    if "card_description" in correction:
        issues.extend(_card_shape(correction["card_description"]))
    return issues


def apply_evidence_changes(current: list, changes: dict) -> tuple[list, list[str]]:
    """(the new evidence list, issues): the stored entries minus `retire`, then `add`.

    A re-anchored entry takes a new id: an id this paper carries (or carried, the
    retention gate's half) is never handed out again, so a video or a link to
    #ev-NN that predates the correction lands on the correction that retired it.
    Every retired id must be named by a corrections_append entry (retention gate).
    The added entries are held to the publish rule by the evidence gate (shape,
    `supported`, every anchor on exactly one paragraph of the markdown and of the
    served page); the claim itself is the writing session's judgement, the quote
    check against the archived source text the studio's (`paper correct
    --evidence-changes`).
    """
    retire, add = changes.get("retire", []), changes.get("add", [])
    current_ids = [entry["id"] for entry in current]
    issues = [f"{ev} is not an evidence id of this paper" for ev in retire if ev not in current_ids]
    issues += [
        f"{entry['id']} is a current evidence id: a re-anchored entry takes a new id"
        for entry in add
        if isinstance(entry, dict) and entry.get("id") in current_ids
    ]
    return [entry for entry in current if entry["id"] not in retire] + list(add), issues


def apply_image_changes(stored: list, changes: dict, served: str) -> tuple[list, list[str]]:
    """(the new probative_images, issues): flip `verified` false -> true, drop entries.

    Only within the stored list: every named web path must be exactly one stored
    entry, `verify` flips only a stored `verified: false` (an entry without the
    flag predates it, theo_image_gate), and a dropped picture must no longer be
    shown by the served text (its record carries the credit the page prints). The
    caller also refuses dropping the hero's picture. A changed picture file is
    `--patch-images`, never this.
    """
    verify, drop = changes.get("verify", []), changes.get("drop", [])
    paths = [entry.get("web_path") if isinstance(entry, dict) else None for entry in stored]
    issues = [
        f"{path}: the stored probative_images hold {paths.count(path)} entries for it, not "
        "exactly one (a correction changes only pictures the paper carries)"
        for path in [*verify, *drop]
        if paths.count(path) != 1
    ]
    issues += [
        f"{path}: its stored entry is not marked verified: false; only a false flag is flipped"
        for path in verify
        if paths.count(path) == 1 and stored[paths.index(path)].get("verified") is not False
    ]
    from pipeline.lyra import theo_image_gate

    shown = {figure["src"] for figure in theo_image_gate.parse_figures(served)}
    issues += [
        f"{path}: the text still shows this picture; remove its image block in `report` first"
        for path in drop
        if path in shown
    ]
    images = [
        {**entry, "verified": True} if entry.get("web_path") in verify else entry
        for entry in stored
        if not (isinstance(entry, dict) and entry.get("web_path") in drop)
    ]
    return images, issues


def check_hero_choice(
    request_id: str,
    web_path: str,
    probative_images: list,
    current_hero: dict | None,
    *,
    served_root: Path,
) -> tuple[dict, dict | None]:
    """(gate, the new hero dict or None): a hero the paper already carries, fit to be a banner.

    The picture must be exactly one entry of the paper's probative_images (after
    this correction's image changes), never a new file (owner 2026-10-20: no new
    images); not marked `verified: false`; not the current hero; and, measured on
    the served file, landscape and at least HERO_MIN_WIDTH wide (the owner's
    banner rule of 2026-10-06: no portrait; that it shows no person is the
    writing session's look at the picture, not code). The dict is
    hero_picker.hero_from_entry of that entry, stored as hero_image and
    published_hero_image alike (spec 2.6.3).
    """
    from pipeline.lyra.hero_picker import HERO_MIN_WIDTH, hero_from_entry

    matches = [e for e in probative_images if isinstance(e, dict) and e.get("web_path") == web_path]
    if len(matches) != 1:
        return _gate(
            [
                f"{web_path}: the paper's probative_images hold {len(matches)} entries for it, "
                "not exactly one (a hero is a picture the paper already carries, never a new one)"
            ]
        ), None
    entry = matches[0]
    issues = []
    if entry.get("verified") is False:
        issues.append(f"{web_path} is marked verified: false: nobody has opened this picture")
    if current_hero is not None and current_hero.get("src") == web_path:
        issues.append(f"{web_path} is already the hero")
    match = _IMAGE_PATH_RE.fullmatch(web_path)
    if match is None or match["rid"] != request_id:
        issues.append(f"{web_path} is not a picture in research-images/{request_id}/")
        return _gate(issues), hero_from_entry(entry)
    from PIL import Image

    file = served_root / "research-images" / request_id / match["name"]
    try:
        with Image.open(file) as picture:
            width, height = picture.size
    except OSError as exc:  # missing or not an image: the gate names it, nothing is written
        issues.append(f"{web_path}: the size of {file} cannot be read: {exc}")
        return _gate(issues), hero_from_entry(entry)
    if width < height:
        issues.append(f"{web_path} is portrait ({width}x{height}): a banner is landscape")
    if width < HERO_MIN_WIDTH:
        issues.append(f"{web_path} is {width} px wide, below the banner minimum {HERO_MIN_WIDTH}")
    return _gate(issues, width=width, height=height), hero_from_entry(entry)


def _hero_paths(hero: dict | None) -> set[str]:
    return {hero[key] for key in ("src", "web_path") if hero and isinstance(hero.get(key), str)}


def _apply_parts(
    request_id: str,
    current: dict,
    correction: dict,
    served: str,
    *,
    served_root: Path,
) -> tuple[dict, dict[str, dict]]:
    """(the changed parts of the paper, their gates) for the small kinds a correction sends.

    Gates, one per kind sent: `evidence_changes`, `image_changes`, `hero`, `card`.
    The evidence list a correction stores comes from here too: `evidence` (the
    complete list, `--with-report`), else `evidence_changes`, else the stored one.
    """
    parts: dict[str, Any] = {}
    gates: dict[str, dict] = {}
    if "evidence_changes" in correction:
        parts["evidence"], issues = apply_evidence_changes(
            current.get("evidence", []), correction["evidence_changes"]
        )
        gates["evidence_changes"] = _gate(issues)
    else:
        parts["evidence"] = correction.get("evidence", current.get("evidence", []))
    images = current.get("probative_images") or []
    image_issues: list[str] = []
    if "probative_image_changes" in correction:
        images, image_issues = apply_image_changes(
            images, correction["probative_image_changes"], served
        )
        parts["probative_images"] = images
    hero = current.get("hero_image")
    if "hero_image" in correction:
        gates["hero"], hero = check_hero_choice(
            request_id,
            correction["hero_image"]["web_path"],
            images,
            current.get("hero_image"),
            served_root=served_root,
        )
        parts["hero_image"] = parts["published_hero_image"] = hero
    if "probative_image_changes" in correction:
        image_issues += [
            f"{path} is the hero's picture; name another hero in hero_image first"
            for path in correction["probative_image_changes"].get("drop", [])
            if path in _hero_paths(hero)
        ]
        gates["image_changes"] = _gate(image_issues)
    if "card_description" in correction:
        card = correction["card_description"]
        parts["card_description"] = card
        stored_card = current.get("card_description") or ""
        # A paper published before the publish gate's limit can carry a longer card: a correction
        # fixes it in place and may keep its length, but never lengthens a card past the limit.
        limit = max(MAX_CARD_CHARS, len(stored_card))
        card_issues = ["card_description equals the stored one"] if card == stored_card else []
        if len(card) > limit:
            card_issues.append(
                f"card_description must be 1-{limit} characters ({MAX_CARD_CHARS}, or the stored "
                "card's length when that is longer: a correction never lengthens it past that)"
            )
        gates["card"] = _gate(card_issues)
    return parts, gates


def _update_result(session: Any, row: Any, stored: dict) -> None:
    """Guarded write of a public paper's result_json (nothing else of the row changes)."""
    updated = session.execute(
        _UPDATE_RESULT_SQL,
        {"id": row.id, "result": json.dumps(stored), "previous": row.result_json},
    )
    if updated.rowcount != 1:
        session.rollback()
        raise PublishConflictError(f"{row.id} changed between read and write; nothing committed")


def check_dossier_source(session: Any, request_id: str, run_id: str) -> tuple[dict, dict | None]:
    """The fresh Theo run a full republish was written from (C5 `dossier_request_id`).

    Owner decisions 17 and 18: a legacy paper rewritten from a new Theo run on
    its question keeps its slug and published_at, so the rewrite republishes the
    public paper and takes the run's dossier. The run must exist, be
    'researched' and not be the paper itself. Returns (gate, the run's C2
    dossier summary when the gate passes, else None); the gate records the
    run's id and status, so the journal row names both runs.
    """
    run = None if run_id == request_id else session.execute(_ROW_SQL, {"id": run_id}).fetchone()
    status = run.status if run is not None else None
    if run_id == request_id:
        issues = ["dossier_request_id names the paper being republished"]
    elif run is None:
        issues = [f"research request {run_id} does not exist"]
    elif status != "researched":
        issues = [f"research request {run_id} is {status!r}, not 'researched'"]
    else:
        issues = []
    gate = _gate(issues, request_id=run_id, status=status)
    return gate, (None if issues else _stored_result(run)["dossier"])


def _close_dossier_run(session: Any, run_id: str, request_id: str) -> None:
    """Close the run whose dossier a republish used, in the republish's transaction.

    It leaves `theo_dossier list` and the feeder's unwritten-dossier count
    (Task 14); a run that is no longer 'researched' aborts the republish.
    """
    closed = session.execute(
        _CLOSE_DOSSIER_RUN_SQL,
        {"id": run_id, "reason": f"dossier used by the republish of {request_id}"},
    )
    if closed.rowcount != 1:
        session.rollback()
        raise PublishConflictError(f"{run_id} is no longer 'researched'; nothing committed")


def correct_paper(
    session: Any,
    request_id: str,
    correction: dict,
    *,
    bundle_sha256: str,
    dry_run: bool,
    images_root: Path = RESEARCH_IMAGES_DIR,
    served_root: Path = SERVED_DATA_DIR,
) -> PublishOutcome:
    """Re-gate and apply a correction to a public paper (contract C5).

    Three kinds: a log entry only (report and published_report stay exactly as
    stored, and the gates run on the text the page serves); a text correction
    (report and published_report change together, title, card, images, hero,
    quality_score and writer stay, except that `rewrite: true` stores this
    correction's writer); or, with `result`, a full republish that replaces the
    paper wholesale (a Claude rewrite of a legacy M3 paper, spec 2.6 step 4),
    gated like a first publish. A full republish and a `rewrite: true` text
    correction (owner decision 18's rewrite from the stored text) are announced
    with the same owner notice as a first publish (owner decision 21); a small
    fix and a log entry send none. The corrections log grows in every case,
    every evidence id is kept unless a correction names it, and slug,
    published_at and published_by never change (owner decision 19: a founder
    who published the legacy paper stays its publisher; the writer record says
    who wrote the rewrite). A full
    republish written from a fresh Theo run names it in `dossier_request_id`
    (owner decisions 17 and 18): the `dossier_source` gate checks the run, the
    stored `dossier` becomes the run's summary, and the run is closed in the
    same transaction. The CLI refuses `result` together with `report` or
    `evidence`, a `rewrite` that is not true, comes without `report` or with
    `evidence`, and a `dossier_request_id` without `result` (exit 2).

    The small kinds of owner decision D60 (2026-10-24) change one part besides
    the text, alone or together with `report`, and only within what the paper
    carries (_apply_parts): `probative_image_changes` flips stored `verified:
    false` flags to true or drops stored entries; `hero_image` names a picture of
    the paper's own probative_images as the banner; `card_description` replaces
    the card (the API's `summary`); `evidence_changes` retires evidence ids (each
    named by a corrections_append entry) and adds re-anchored entries under new
    ids. Each adds its gate (`image_changes`, `hero`, `card`, `evidence_changes`)
    and every other gate runs on the result as for a text correction. None of
    them stores a writer or sends the owner notice: the stored writer stays (the
    owner's stamp decision of 2026-10-20). The CLI refuses them with `result`, and
    `evidence_changes` with `evidence` or `rewrite` (exit 2).

    The quality gate recomputes the title terms from the served text
    (check_quality): a stored `undefined_title_terms` no longer holds a paper
    whose text carries its title terms.

    The corrections log is appended to, so sending one correction twice would
    leave two identical entries on the page -- 42 of them did (rule 7). A
    correction whose sha256 is the paper's newest journal row is therefore not
    written twice: the outcome carries that journal id and `already_applied`.
    """
    from pipeline.indexnow import page_url

    row = _read_row(session, request_id)
    repeated = _already_applied(
        session, request_id, action="correct", bundle_sha256=bundle_sha256, dry_run=dry_run
    )
    if repeated is not None:
        return repeated
    current = _stored_result(row)
    stored_corrections = current.get("corrections", [])
    republish = "result" in correction
    # Claude's text replaces the public one wholesale: a full republish, or a
    # legacy paper rewritten from its stored text (C5 `rewrite`, owner decision
    # 18). Either stores this correction's writer and notifies the owner.
    claude_rewrite = republish or correction.get("rewrite") is True
    dossier_run = correction.get("dossier_request_id")
    dossier = None
    gates: dict[str, dict] = {
        "status": check_live_status(row.status, row.is_public),
        # published_at is `timestamp without time zone`, written as NOW() by the
        # UTC database: its date is the UTC publication day.
        "shape": check_correction_shape(
            correction,
            published_on=row.published_at.date() if row.published_at is not None else None,
            today=datetime.now(UTC).date(),
        ),
    }
    stored: dict = {}
    served = ""
    if gates["status"]["passed"] and gates["shape"]["passed"]:
        if republish:
            paper = correction["result"]
            gates["snapshot"] = check_snapshot(paper)
            if dossier_run is not None:
                gates["dossier_source"], dossier = check_dossier_source(
                    session, request_id, dossier_run
                )
            served = paper["report"]
            quality_score, require_stored_passed = paper["quality_score"], True
        else:
            # The page serves published_report (report only on a legacy row
            # without one). The founder block workflow assembles published_report
            # from the approved blocks, so it can differ from report: a
            # correction without `report` keeps both as stored and is gated on
            # the served text, never on the draft.
            if "report" in correction:
                served = correction["report"]
            else:
                served = current.get("published_report") or current.get("report", "")
            parts, part_gates = _apply_parts(
                request_id, current, correction, served, served_root=served_root
            )
            gates.update(part_gates)
            paper = {**current, **parts}
            quality_score, require_stored_passed = current.get("quality_score") or {}, False
        gates["retention"] = check_evidence_retention(
            current.get("evidence", []),
            paper["evidence"],
            stored_corrections,
            correction["corrections_append"],
        )
        gates["artifact"], audit = check_artifact(served)
        gates["quality"] = check_quality(
            quality_score,
            audit,
            title=paper["title"],
            report=served,
            require_stored_passed=require_stored_passed,
        )
        gates["evidence"] = check_evidence(served, paper["title"], paper["evidence"])
        gates["images"] = check_images(
            request_id,
            served,
            paper.get("probative_images") or [],
            paper.get("hero_image"),
            images_root=images_root,
        )
        gates["pictures"] = check_pictures(
            request_id,
            served,
            paper.get("probative_images") or [],
            served_root=served_root,
        )
        stored = {
            **current,
            **paper,
            "corrections": [*stored_corrections, *correction["corrections_append"]],
            "audit": audit,
        }
        if republish or "report" in correction:
            stored["report"] = stored["published_report"] = served
        if claude_rewrite:
            stored["writer"] = correction["writer"]
        if dossier is not None:
            # The rewrite's research basis (C7): the fresh run's dossier summary.
            stored["dossier"] = dossier
        gates["page"] = check_page(request_id, stored)
    outcome = PublishOutcome(
        ok=all(gate["passed"] for gate in gates.values()),
        action="correct",
        request_id=request_id,
        dry_run=dry_run,
        slug=row.slug,
        url=page_url(f"/research/{row.slug}") if row.slug else None,
        gates=gates,
    )
    if dry_run or not outcome.ok:
        return outcome

    _update_result(session, row, stored)
    if dossier_run is not None:
        _close_dossier_run(session, dossier_run, request_id)
    outcome.journal_id = _journal(
        session,
        request_id=request_id,
        action="correct",
        slug=row.slug,
        writer=correction["writer"],
        bundle_sha256=bundle_sha256,
        gates=gates,
    )
    session.commit()
    _verify(session, request_id, result=stored, slug=row.slug)
    outcome.side_effects = run_publish_side_effects(
        request_id=request_id,
        slug=row.slug,
        title=stored["title"],
        paper_text=served,
        author_username=row.published_by,
        author_discord_id=row.user_id,
        # `timestamp without time zone`, written as NOW() by the UTC database: the same
        # '+00:00' form a first publish indexes.
        published_at=row.published_at.replace(tzinfo=UTC).isoformat(),
        reindex=True,
    )
    if claude_rewrite:
        # The same paper_published notice as a first publish (owner decision 21,
        # spec 0: Claude publishes automatically and the owner is notified).
        outcome.side_effects = {
            **outcome.side_effects,
            "notify": notify_published(
                request_id,
                stored["title"],
                row.slug,
                outcome.url,
                outcome.journal_id,
                correction["writer"],
            ),
        }
    _record_side_effects(session, outcome.journal_id, outcome.side_effects)
    return outcome


# ---------------------------------------------------------------------------
# Image patch (rule 8, report class H.2)
# ---------------------------------------------------------------------------

#: One embedded image as the page renders it: the `![alt](path)` line, then the
#: caption line and the `[Source](url)` line `theo_image_captions.image_markdown`
#: writes after it. The alt text of a studio image is a `gallery:` marker, so the
#: line is matched on the path alone.
_IMAGE_LINE_RE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<path>[^)]+)\)\s*$")
_CAPTION_LINE_RE = re.compile(r"^\*[^*\n].*\*\s*$")
_SOURCE_LINE_RE = re.compile(r"^\[Source\]\((?P<url>[^)\n]+)\)\s*$")
_PATCH_ENTRY_KEYS = frozenset({"old_web_path", "markdown"})


def _image_block_end(lines: list[str], start: int) -> int:
    """First line after an image and its optional caption and source credit."""
    end = start + 1
    while end < len(lines) and not lines[end].strip():
        end += 1
    if end == len(lines) or not _CAPTION_LINE_RE.match(lines[end]):
        return start + 1
    end += 1
    if end < len(lines) and _SOURCE_LINE_RE.match(lines[end]):
        end += 1
    return end


def _image_block(text: str, old_web_path: str) -> tuple[int, int]:
    """The (start, end) character range of the image block `old_web_path` renders.

    The block is the `![...](path)` line, an optional blank line, the caption line
    and the `[Source](url)` line. Raises PublishInputError when the paper does not
    carry exactly one such block in that shape -- a patch that guessed which lines
    belong to a picture would rewrite the reader's page on a guess, and one that
    stopped at the caption would leave the old picture's credit under the new
    picture.
    """
    lines = text.split("\n")
    hits = [
        index
        for index, line in enumerate(lines)
        if _IMAGE_LINE_RE.match(line) and _IMAGE_LINE_RE.match(line)["path"] == old_web_path
    ]
    if len(hits) != 1:
        raise PublishInputError(
            f"{old_web_path}: the text renders {len(hits)} such images, not exactly one"
        )
    start = hits[0]
    end = _image_block_end(lines, start)
    # Blank lines *after* the block stay outside it: they are the paragraph break
    # to the next paragraph, and the replacement markdown ends with exactly one
    # newline (theo_image_captions.image_markdown).
    return sum(len(line) + 1 for line in lines[:start]), sum(len(line) + 1 for line in lines[:end])


def apply_image_replacements(text: str, replacements: list[dict]) -> str:
    """Swap each replaced image's block for the markdown the patch carries.

    Everything outside the named blocks is byte-identical: that is the promise
    of a patch path (report class H.2 -- changing a picture must not mean
    republishing a public paper's whole text).
    """
    for replacement in replacements:
        start, end = _image_block(text, replacement["old_web_path"])
        text = text[:start] + replacement["markdown"] + text[end:]
    return text


def check_patch_shape(patch: dict, *, published_on: date | None, today: date) -> dict:
    """Value types of an image patch input (the CLI checked the keys, C9).

    `probative_images` is the complete new list, not a delta: the page's image
    set is replaced wholesale so a removed picture cannot survive in the list
    while its block is gone from the text.
    """
    issues = check_writer(patch.get("writer"))
    images = patch.get("probative_images")
    if not isinstance(images, list) or not images:
        issues.append("probative_images must be a non-empty list: it replaces the stored list")
    else:
        for index, entry in enumerate(images):
            if not isinstance(entry, dict):
                issues.append(f"probative_images[{index}] must be an object")
            elif not (isinstance(entry.get("web_path"), str) and entry["web_path"].strip()):
                issues.append(f"probative_images[{index}].web_path must be a non-empty string")
    replacements = patch.get("replacements")
    if not isinstance(replacements, list) or not replacements:
        issues.append("replacements must be a non-empty list: a patch changes at least one image")
    else:
        for index, replacement in enumerate(replacements):
            label = f"replacements[{index}]"
            if not isinstance(replacement, dict):
                issues.append(f"{label} must be an object")
                continue
            unknown = sorted(set(replacement) - _PATCH_ENTRY_KEYS)
            if unknown:
                issues.append(f"{label} has unknown keys {unknown}")
            if not (
                isinstance(replacement.get("old_web_path"), str)
                and replacement["old_web_path"].strip()
            ):
                issues.append(f"{label}.old_web_path must be a non-empty string")
            markdown = replacement.get("markdown")
            if not (isinstance(markdown, str) and markdown.strip()):
                issues.append(f"{label}.markdown must be a non-empty string")
                continue
            lines = markdown.split("\n")
            if not _IMAGE_LINE_RE.match(lines[0]):
                issues.append(f"{label}.markdown must start with an ![alt](path) line")
            elif any(line.strip() for line in lines[_image_block_end(lines, 0) :]):
                issues.append(f"{label}.markdown must contain only one image block")
    issues.extend(
        _correction_entry_issues(
            patch.get("corrections_append"), earliest=published_on, latest=today
        )
    )
    return _gate(issues)


def _patch_target_issues(current: dict, patch: dict, texts: dict[str, str]) -> list[str]:
    """Every replaced image exists in the stored list and in the text, once."""
    issues: list[str] = []
    stored_paths = [
        entry.get("web_path")
        for entry in current.get("probative_images") or []
        if isinstance(entry, dict)
    ]
    new_paths = {entry["web_path"] for entry in patch["probative_images"]}
    for index, replacement in enumerate(patch["replacements"]):
        old = replacement["old_web_path"]
        if stored_paths.count(old) != 1:
            issues.append(
                f"replacements[{index}]: probative_images holds {stored_paths.count(old)} entries "
                f"for {old}, not exactly one"
            )
        rendered = _IMAGE_REF_RE.findall(replacement["markdown"])
        if not rendered:
            issues.append(f"replacements[{index}].markdown references no image path")
        for path in rendered:
            if path not in new_paths:
                issues.append(
                    f"replacements[{index}].markdown references {path}, which the new "
                    "probative_images does not carry"
                )
        for name, body in texts.items():
            if body is None:
                continue
            try:
                _image_block(body, old)
            except PublishInputError as exc:
                issues.append(f"replacements[{index}] in {name}: {exc}")
    return issues


def patch_images(
    session: Any,
    request_id: str,
    patch: dict,
    *,
    bundle_sha256: str,
    dry_run: bool,
    images_root: Path = RESEARCH_IMAGES_DIR,
    served_root: Path = SERVED_DATA_DIR,
) -> PublishOutcome:
    """Replace pictures in a public paper without republishing its text (rule 8).

    `correct_paper` writes `probative_images` only within the stored list (a
    `verified` flag flipped, an entry dropped, D60), never a new picture, so
    before this a picture could only change through a full republish, which
    replaces the whole stored text of a live paper -- the report's 7 dead
    image URLs would have cost 7 republications. This action writes the image
    list and swaps the replaced images' markdown blocks, byte for byte outside
    those blocks, and nothing else of the paper: slug, published_at,
    published_by, title, card, evidence, videos and quality_score stay.

    The patch carries the finished markdown, not a caption to assemble: the
    studio writes the block (theo_image_captions.image_markdown), the server
    only moves it. The corrections log grows, because the page a reader sees
    changed, and the write is journalled and idempotent per input hash like
    every other (rule 7).
    """
    from pipeline.indexnow import page_url

    row = _read_row(session, request_id)
    repeated = _already_applied(
        session, request_id, action="patch_images", bundle_sha256=bundle_sha256, dry_run=dry_run
    )
    if repeated is not None:
        return repeated
    current = _stored_result(row)
    stored_corrections = current.get("corrections", [])
    gates: dict[str, dict] = {
        "status": check_live_status(row.status, row.is_public),
        "shape": check_patch_shape(
            patch,
            published_on=row.published_at.date() if row.published_at is not None else None,
            today=datetime.now(UTC).date(),
        ),
    }
    stored: dict = {}
    patched: dict[str, str] = {}
    if gates["status"]["passed"] and gates["shape"]["passed"]:
        evidence = current.get("evidence", [])
        gates["retention"] = check_evidence_retention(
            evidence, evidence, stored_corrections, patch["corrections_append"]
        )
        texts = {"report": current.get("report")}
        if "published_report" in current:
            texts["published_report"] = current["published_report"]
        gates["targets"] = _gate(_patch_target_issues(current, patch, texts))
        if gates["targets"]["passed"]:
            for name, report_text in texts.items():
                patched[name] = apply_image_replacements(report_text, patch["replacements"])
            served = patched.get("published_report", patched["report"])
            gates["artifact"], audit = check_artifact(served)
            gates["images"] = check_images(
                request_id,
                served,
                patch["probative_images"],
                current.get("hero_image"),
                images_root=images_root,
            )
            gates["pictures"] = check_pictures(
                request_id,
                served,
                patch["probative_images"],
                served_root=served_root,
            )
            stored = {
                **current,
                **patched,
                "probative_images": patch["probative_images"],
                "corrections": [*stored_corrections, *patch["corrections_append"]],
                "audit": audit,
            }
            gates["page"] = check_page(request_id, stored)
    outcome = PublishOutcome(
        ok=all(gate["passed"] for gate in gates.values()),
        action="patch_images",
        request_id=request_id,
        dry_run=dry_run,
        slug=row.slug,
        url=page_url(f"/research/{row.slug}") if row.slug else None,
        gates=gates,
    )
    if dry_run or not outcome.ok:
        return outcome

    _update_result(session, row, stored)
    outcome.journal_id = _journal(
        session,
        request_id=request_id,
        action="patch_images",
        slug=row.slug,
        writer=patch["writer"],
        bundle_sha256=bundle_sha256,
        gates=gates,
    )
    session.commit()
    _verify(session, request_id, result=stored, slug=row.slug)
    # The page's text changed, so IndexNow and Qdrant see the new one; a picture
    # is not a rewrite, so the owner is not notified (as for a small fix).
    outcome.side_effects = run_publish_side_effects(
        request_id=request_id,
        slug=row.slug,
        title=stored["title"],
        paper_text=stored.get("published_report") or stored["report"],
        author_username=row.published_by,
        author_discord_id=row.user_id,
        published_at=row.published_at.replace(tzinfo=UTC).isoformat(),
        reindex=True,
    )
    _record_side_effects(session, outcome.journal_id, outcome.side_effects)
    return outcome


def check_video_shape(video: dict) -> dict:
    """Value types of a video registration (the CLI checked the keys, contract C6).

    An optional `poster` must be exactly poster_web_path(request_id,
    youtube_id): our own studio thumbnail in the paper's folder (owner decision
    13). Whether the file exists is the images gate's business.
    """
    issues = check_writer(video.get("writer"))
    if not (
        isinstance(video.get("youtube_id"), str) and YOUTUBE_ID_RE.fullmatch(video["youtube_id"])
    ):
        issues.append("youtube_id must be an 11-character YouTube id")
    if "poster" in video and video["poster"] != poster_web_path(
        video["request_id"], video["youtube_id"]
    ):
        issues.append("poster must be /data/research-images/<request_id>/video_<youtube_id>.jpg")
    if not (isinstance(video.get("title"), str) and video["title"].strip()):
        issues.append("title must be a non-empty string")
    published_at = video.get("published_at")
    try:
        valid_time = (
            isinstance(published_at, str)
            and datetime.fromisoformat(published_at).tzinfo is not None
        )
    except ValueError:
        valid_time = False
    if not valid_time:
        issues.append("published_at must be an ISO 8601 date-time with a UTC offset")
    stamps = video.get("evidence_timestamps")
    if not isinstance(stamps, dict):
        issues.append("evidence_timestamps must be an object")
    else:
        for ev, seconds in stamps.items():
            if not (isinstance(seconds, int) and not isinstance(seconds, bool) and seconds >= 0):
                issues.append(f"evidence_timestamps[{ev!r}] must be a whole number of seconds >= 0")
    return _gate(issues)


def register_video(
    session: Any,
    request_id: str,
    video: dict,
    *,
    bundle_sha256: str,
    dry_run: bool,
    images_root: Path = RESEARCH_IMAGES_DIR,
) -> PublishOutcome:
    """Append a YouTube video to result_json.videos of a public paper (C6) and ping IndexNow.

    A `poster` (owner decision 13) is stored with the video only when the
    registration sends one, and only once its file exists in the paper's
    folder: the images gate runs check_images on it. Without a poster the
    images gate checks nothing and the page keeps its posterless player.

    A registration whose sha256 is the paper's newest journal row is not
    written twice (rule 7).
    """
    from pipeline.indexnow import page_url
    from pipeline.indexnow import submit as indexnow_submit

    row = _read_row(session, request_id)
    repeated = _already_applied(
        session, request_id, action="register_video", bundle_sha256=bundle_sha256, dry_run=dry_run
    )
    if repeated is not None:
        return repeated
    gates: dict[str, dict] = {
        "status": check_live_status(row.status, row.is_public),
        "shape": check_video_shape(video),
    }
    current = _stored_result(row)
    stored: dict = {}
    if gates["status"]["passed"] and gates["shape"]["passed"]:
        # A timestamp may name a current evidence id or one a correction retired
        # (a video made before the correction keeps it): the page's anchor_ids.
        current_ids = {entry["id"] for entry in current.get("evidence", [])}
        retired = {
            entry["evidence_id"]
            for entry in current.get("corrections", [])
            if entry.get("evidence_id")
        } - current_ids
        gates["evidence_refs"] = _gate(
            [
                f"{ev} is neither an evidence id of this paper nor retired by a correction"
                for ev in sorted(set(video["evidence_timestamps"]) - current_ids - retired)
            ]
        )
        already = any(v.get("youtube_id") == video["youtube_id"] for v in current.get("videos", []))
        gates["duplicate"] = _gate(
            [f"video {video['youtube_id']} is already registered"] if already else []
        )
        gates["images"] = check_images(
            request_id,
            "",
            [{"web_path": video["poster"]}] if "poster" in video else [],
            None,
            images_root=images_root,
        )
        entry = {
            "youtube_id": video["youtube_id"],
            "title": video["title"],
            "published_at": video["published_at"],
            "evidence_timestamps": video["evidence_timestamps"],
            "registered_at": datetime.now(UTC).isoformat(),
        }
        if "poster" in video:
            entry["poster"] = video["poster"]
        stored = {**current, "videos": [*current.get("videos", []), entry]}
        gates["page"] = check_page(request_id, stored)
    outcome = PublishOutcome(
        ok=all(gate["passed"] for gate in gates.values()),
        action="register_video",
        request_id=request_id,
        dry_run=dry_run,
        slug=row.slug,
        url=page_url(f"/research/{row.slug}") if row.slug else None,
        gates=gates,
    )
    if dry_run or not outcome.ok:
        return outcome

    _update_result(session, row, stored)
    outcome.journal_id = _journal(
        session,
        request_id=request_id,
        action="register_video",
        slug=row.slug,
        writer=video["writer"],
        bundle_sha256=bundle_sha256,
        gates=gates,
    )
    session.commit()
    _verify(session, request_id, result=stored, slug=row.slug)
    outcome.side_effects = {
        "indexnow": {"ok": indexnow_submit([page_url(f"/research/{row.slug}")])},
        "api_cache": drop_public_api_cache(),
    }
    _record_side_effects(session, outcome.journal_id, outcome.side_effects)
    return outcome


# ---------------------------------------------------------------------------
# Maintenance tools (Task 21b). A journalled paper changes only through this module.
# ---------------------------------------------------------------------------

#: SQL condition on a research_requests row (unqualified column, no alias): its
#: result_json carries one of the four keys only this module writes and the
#: paper page validates (stream B's PAPER_EXTRAS_COLUMNS). Such a paper changes
#: only through theo_publish, where every write passes the page's own
#: validators and is journalled (C7). The maintenance tools that rewrite
#: result_json (the image backfills and cleaners in pipeline/lyra, the citation
#: repair, the payload swap and the gallery script in scripts/) put
#: `AND NOT (JOURNALLED_PAPER_SQL)` into their row SELECT and their UPDATE.
#: A NULL result_json satisfies neither the condition nor its NOT (SQL NULL),
#: so those statements never reach a row without a payload. The one definition.
JOURNALLED_PAPER_SQL = "result_json::jsonb ?| array['evidence','videos','corrections','writer']"

_NAMED_JOURNALLED_SQL = text(
    "SELECT 1 FROM research_requests "
    f"WHERE (slug = :name OR id::text = :name) AND {JOURNALLED_PAPER_SQL}"
)
_UNJOURNALLED_UPDATE_SQL = text(
    "UPDATE research_requests SET result_json = :json "
    f"WHERE id = :id AND NOT ({JOURNALLED_PAPER_SQL})"
)


class JournalledPaperError(RuntimeError):
    """A maintenance tool reached a paper that changes only through theo_publish."""


def refuse_journalled_paper(conn: Any, name: str) -> None:
    """Raise when the paper a maintenance tool names (slug or request id) is journalled.

    The tools' own SELECT skips a journalled row, so without this a run that
    names one would print "No papers found" instead of saying why.
    """
    if conn.execute(_NAMED_JOURNALLED_SQL, {"name": name}).fetchone() is not None:
        raise JournalledPaperError(
            f"{name}: a journalled paper changes only through theo_publish --correct"
        )


def fetch_unjournalled_papers(engine: Engine, slug: str | None) -> list[dict]:
    """Read public completed papers for image maintenance, newest first for --all.

    Refuse a named journalled paper before reading its payload. The SELECT
    still excludes journalled papers if one changed since that check.
    """
    sql = (
        "SELECT id::text, slug, result_json FROM research_requests "
        "WHERE is_public = TRUE AND status = 'completed' "
        f"AND NOT ({JOURNALLED_PAPER_SQL})"
    )
    with engine.connect() as conn:
        if slug:
            refuse_journalled_paper(conn, slug)
            rows = conn.execute(text(f"{sql} AND slug = :slug"), {"slug": slug}).fetchall()
        else:
            rows = conn.execute(text(f"{sql} ORDER BY published_at DESC")).fetchall()
    return [{"id": row.id, "slug": row.slug, "result_json": row.result_json} for row in rows]


def write_unjournalled_result(conn: Any, request_id: str, result: dict) -> None:
    """A maintenance tool's write of result_json, never onto a journalled paper.

    The tools read first and write later (the image backfill spends minutes of
    LLM calls on each paper): a paper theo_publish wrote in between is
    journalled by then, and this UPDATE matches no row instead of overwriting
    it. The caller commits.
    """
    written = conn.execute(_UNJOURNALLED_UPDATE_SQL, {"id": request_id, "json": json.dumps(result)})
    if written.rowcount != 1:
        conn.rollback()
        raise JournalledPaperError(
            f"{request_id}: journalled or deleted since it was read; nothing written "
            "(a journalled paper changes only through theo_publish --correct)"
        )
