"""Quality judge with backward routing for the Theo agentic pipeline.

Evaluates papers and returns structured routing decisions that tell the
master convergence loop which stage to re-run and what to fix.

The judge scores 7 dimensions (D1-D7) AND identifies specific problems
with their pipeline stage origin and remediation action.

Pass condition: score >= 72 AND zero attribution/fidelity failures.
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"
PASS_THRESHOLD = 72
_DIMENSION_MAX = 10
_COVERAGE_WEIGHT = 2
_JUDGE_DIMENSIONS = (
    "attribution_accuracy",
    "source_fidelity",
    "evidence_honesty",
    "coherence",
    "question_fidelity",
)
_MAX_SCORE = _DIMENSION_MAX * (_COVERAGE_WEIGHT + 1 + len(_JUDGE_DIMENSIONS))

# Stage number mapping for backward routing
STAGE_NUMBERS = {
    "web_search": 2,
    "source_audit": 3,
    "specialist_analysis": 4,
    "synthesis": 5,
    "debate": 6,
    "moderator": 7,
    "paper_assembly": 8,
}


def _score_d1(audit_result: dict) -> int:
    """D1: Citation Coverage. Score 0-10 based on uncited paragraphs."""
    uncited = audit_result["uncited_paragraphs"]
    return max(0, _DIMENSION_MAX - uncited)


def _score_d2(audit_result: dict) -> int:
    """D2: Reference Integrity. Score 0-10 based on invalid/orphaned refs."""
    invalid = len(audit_result["invalid_markers"])
    orphaned = len(audit_result["orphaned_refs"])
    return max(0, _DIMENSION_MAX - invalid - orphaned)


def _judge_fields(data: object) -> tuple[dict[str, int | float], list[dict]]:
    """Only score complete judgments. Keep usable findings for the claim removal pass."""
    if not isinstance(data, dict) or not isinstance(data.get("problems"), list):
        logger.error("Quality judge response lacks a problems list")
        return {}, []
    raw = data["problems"]
    problems = [
        p
        for p in raw
        if isinstance(p, dict)
        and isinstance(p.get("type"), str)
        and p["type"].strip()
        and all(isinstance(p[key], str) for key in ("stage", "claim", "action") if key in p)
    ]
    if len(problems) != len(raw):
        logger.error("Quality judge returned an invalid problem entry")
        return {}, problems

    dims = data.get("dimensions")
    if not isinstance(dims, dict):
        logger.error("Quality judge response lacks dimensions")
        return {}, problems
    scores = {}
    for key in _JUDGE_DIMENSIONS:
        # Older responses used "hedging" for D5.
        value = dims.get(key, dims.get("hedging") if key == "evidence_honesty" else None)
        if type(value) not in (int, float) or not math.isfinite(value):
            logger.error("Quality judge response lacks a numeric score for %s", key)
            return {}, problems
        scores[key] = min(_DIMENSION_MAX, max(0, value))
    return scores, problems


def judge_paper(
    paper_text: str,
    question: str,
    audit_result: dict,
    source_snippets: list[dict],
    chat_fn,
    model: str,
) -> dict:
    """Judge a research paper and return routing decisions.

    Returns dict with:
        score: int (0-100)
        passed: bool
        problems: list[dict] — each with type, stage, claim, action
        dimensions: dict — D1-D7 scores
        badge: str — Verified/Reviewed/Provisional/Unverified
    """
    # D1 + D2: mechanical scoring from audit
    d1 = _score_d1(audit_result)
    d2 = _score_d2(audit_result)

    # D3-D7: LLM judge call with routing
    scores: dict[str, int | float] = {}
    problems: list[dict] = []

    system = (PROMPTS_DIR / "theo_quality_judge.txt").read_text(encoding="utf-8")

    source_context = "\n".join(
        f"[{s['ref_num']}] {s['title']}\nSnippet: {s['snippet'][:2000]}\n"
        for s in source_snippets[:20]
    )

    paper_excerpt = paper_text[:12000]

    user_msg = (
        f"## Research question\n\n{question}\n\n"
        f"## Paper text (first 12000 chars)\n\n{paper_excerpt}\n\n"
        f"## Source snippets (for verification)\n\n{source_context}"
    )

    # Retry the judge call up to 2 times on JSON parse failure
    for attempt in range(2):
        try:
            raw = chat_fn(model, system, user_msg, 4096)

            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
                cleaned = cleaned.rsplit("```", 1)[0].strip()

            scores, problems = _judge_fields(json.loads(cleaned))
            break  # Success
        except json.JSONDecodeError as exc:
            logger.warning("Quality judge JSON parse failed (attempt %d): %s", attempt + 1, exc)
            if attempt == 1:
                logger.error("Quality judge failed after 2 attempts — D3-D7 scores will be 0")
        except Exception as exc:
            logger.error("Quality judge call failed: %s", exc)
            break  # Don't retry on non-parse errors (API already retries internally)

    # Calculate total score
    dimensions = {
        "citation_coverage": d1 * _COVERAGE_WEIGHT,
        "reference_integrity": d2,
        **(scores or dict.fromkeys(_JUDGE_DIMENSIONS, 0)),
    }
    total = round(sum(dimensions.values()) / _MAX_SCORE * 100)

    # Badge tier
    if total >= 90:
        badge = "Verified"
    elif total >= PASS_THRESHOLD:
        badge = "Reviewed"
    elif total >= 55:
        badge = "Provisional"
    else:
        badge = "Unverified"

    # Pass requires score >= 72 AND zero critical failures
    critical_failures = [
        p for p in problems if p.get("type") in ("attribution_failure", "source_fidelity_failure")
    ]
    passed = bool(scores) and total >= PASS_THRESHOLD and not critical_failures

    return {
        "score": total,
        "passed": passed,
        "badge": badge,
        "problems": problems,
        "dimensions": dimensions,
    }


def get_restart_stage(problems: list[dict]) -> int:
    """Determine which stage to restart from based on judge problems.

    Returns the LOWEST stage number that needs re-running.
    If no problems or only paper_assembly issues, returns 8.
    """
    if not problems:
        return 8

    min_stage = 8
    for problem in problems:
        stage_name = problem.get("stage", "paper_assembly")
        stage_num = STAGE_NUMBERS.get(stage_name, 8)
        if stage_num < min_stage:
            min_stage = stage_num

    return min_stage


def apply_feedback_to_context(ctx, problems: list[dict]) -> None:
    """Apply judge feedback to the pipeline context.

    Strips bad claims from specialist analyses for attribution/fidelity failures.
    Appends search queries for source gaps.
    """
    for problem in problems:
        action = problem.get("action", "")

        if action == "strip_claim" and problem.get("claim"):
            # Remove the offending claim from specialist analyses
            claim_text = problem["claim"].lower()
            for _spec_id, analysis in ctx.specialist_analyses.items():
                findings = analysis.get("findings", [])
                analysis["findings"] = [
                    f for f in findings if claim_text not in f.get("claim", "").lower()
                ]

        elif action == "search_more" and problem.get("suggested_queries"):
            # Append new search queries
            for q in problem["suggested_queries"]:
                if q not in ctx.searched_queries:
                    ctx.search_queries.append(q)
