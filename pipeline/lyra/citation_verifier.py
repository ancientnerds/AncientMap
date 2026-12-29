"""Per-citation verification — confirms every [N] citation is supported by its source.

For each [N] in the output text, sends the sentence + full source snippet to an LLM
and asks: "Does this source support this specific claim?" If not, the citation is
removed. The article generator checks for uncited paragraphs after verification.

This is the FINAL gate before publishing. Nothing passes without verified citations.

Usage:
    from pipeline.lyra.citation_verifier import verify_all_citations

    verified_text = await verify_all_citations(text, sources, settings)
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from pipeline.lyra.config import LyraSettings, _get_settings, call_api
from pipeline.lyra.text_sentences import split_cited_sentences
from pipeline.lyra.theo_citations import (
    _PLACEHOLDER_MARKER_RE,
    CITATION_MARKER_RE,
    has_source_text,
    split_artifact,
)

logger = logging.getLogger(__name__)

_MAX_CONCURRENT = 10  # semaphore cap for concurrent citation checks
_STRUCTURED_ATTEMPTS = 2
_VERDICT_TIMEOUT = 30.0

_VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "supported": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["supported"],
}


def _sentences_by_citation(text: str) -> dict[int, list[str]]:
    """Group sentences by the same numeric id the source map uses, including [01]."""
    grouped: dict[int, list[str]] = {}
    for sentence in split_cited_sentences(text):
        for number in {int(n) for n in CITATION_MARKER_RE.findall(sentence)}:
            grouped.setdefault(number, []).append(sentence)
    return grouped


async def _verify_one_citation(
    sentence: str,
    cite_num: int,
    source_title: str,
    source_snippet: str,
    source_url: str,
    settings: LyraSettings,
    state=None,
) -> tuple[bool, str]:
    """Ask the LLM: does this source support this specific claim?

    Returns (supported, reason) tuple. When `state` is passed, every
    rejection is also appended to state.debug_log so the rejection
    pattern can be inspected from psql after the run completes — the
    raw logger.info trail rolls out of Docker logs within hours.
    """
    # Clean the sentence — remove all [N] markers for clarity
    clean_sentence = CITATION_MARKER_RE.sub("", sentence).strip()

    # Strict-only check. Run 15 audit found that the soft "topical relevance"
    # fallback (used when snippet < 200 chars) was the entry point for
    # citation laundering — title vaguely about ancient civilizations + sentence
    # vaguely about ancient civilizations → "topically relevant" → kept, even
    # though the source never mentioned the actual claim. The verifier is the
    # FINAL gate before publishing; it errs toward removal, not toward
    # "insufficient evidence so let it through."
    system = (
        "You are a fact-checker. You receive a sentence from a journal and a source. "
        "Does this source ACTUALLY support the claim in this sentence? "
        "The source title and snippet are provided. "
        "Answer ONLY whether the source supports the specific claim. "
        "If the source is about a different topic, a different site, a different time period, "
        "or a different person — answer false. "
        "If the snippet is too short to confirm the specific claim, answer false."
    )
    user = (
        f"## Sentence from journal\n{clean_sentence}\n\n"
        f"## Source [{cite_num}]\n"
        f"Title: {source_title}\n"
        f"URL: {source_url}\n"
        f"Content snippet: {source_snippet[:3000]}"
    )

    for attempt in range(_STRUCTURED_ATTEMPTS + 1):
        structured = attempt < _STRUCTURED_ATTEMPTS
        try:
            if structured:
                # Structured output via tool-use trick
                response = await asyncio.to_thread(
                    call_api,
                    system=system,
                    messages=[{"role": "user", "content": user}],
                    max_tokens=512,
                    temperature=0.0,
                    timeout=_VERDICT_TIMEOUT,
                    response_format={
                        "type": "json_schema",
                        "json_schema": {
                            "name": "CitationCheck",
                            "strict": True,
                            "schema": _VERIFY_SCHEMA,
                        },
                    },
                )
            else:
                # Fallback: plain text — ask for yes/no
                response = await asyncio.to_thread(
                    call_api,
                    system=system + "\n\nRespond with ONLY the word 'true' or 'false'.",
                    messages=[{"role": "user", "content": user}],
                    max_tokens=64,
                    temperature=0.0,
                    timeout=_VERDICT_TIMEOUT,
                )

            text = (response.text or "").strip()

            # Only the requested verdict counts. A string such as "false" is
            # truthy in Python and "untrue" contains the word fragment "true".
            if structured:
                cleaned = text
                if cleaned.startswith("```"):
                    cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
                    cleaned = cleaned.rsplit("```", 1)[0].strip()
                result = json.loads(cleaned)
                if not isinstance(result, dict) or not isinstance(result.get("supported"), bool):
                    raise ValueError("citation verdict needs a boolean supported field")
                supported = result["supported"]
                # Only the log reads the reason. It cannot void a clear verdict.
                reason = result.get("reason")
                if not isinstance(reason, str):
                    reason = ""
            else:
                if text.lower() not in ("true", "false"):
                    raise ValueError("citation verdict must be exactly true or false")
                supported = text.lower() == "true"
                reason = ""

            if not supported:
                logger.info(
                    "[verifier] REJECTED [%d] on: %s | Reason: %s",
                    cite_num,
                    clean_sentence[:60],
                    reason[:80],
                )
                # Persist a structured rejection record into debug_log so a
                # post-run audit can classify failure modes (snippet-too-short
                # vs topic-mismatch vs hallucinated-claim) without grepping
                # Docker logs that roll off within hours.
                if state is not None:
                    try:
                        state.log(
                            "verifier_rejection",
                            f"[{cite_num}] {clean_sentence[:120]}",
                            cite_num=cite_num,
                            reason=reason[:240],
                            snippet_len=len(source_snippet or ""),
                            source_title=source_title[:120],
                            source_url=source_url[:240],
                        )
                    except Exception as exc:
                        logger.warning(
                            "[verifier] Could not record rejection [%d]: %s", cite_num, exc
                        )
            return supported, reason

        except Exception as e:
            if structured:
                logger.debug("[verifier] Attempt %d failed for [%d]: %s", attempt + 1, cite_num, e)
                continue
            logger.warning(
                "[verifier] Citation check failed for [%d] after %d attempts: %s",
                cite_num,
                attempt + 1,
                e,
            )
            return False, str(e)

    logger.warning("[verifier] Citation check exhausted retries for [%d]", cite_num)
    return False, "retries exhausted"


async def verify_all_citations(
    text: str,
    sources: list[dict],
    settings: LyraSettings | None = None,
    max_iterations: int = 3,
    state=None,
) -> str:
    """Verify every [N] citation in the text against its source.

    For each citation:
    1. Find the sentence containing [N]
    2. Look up source [N]'s title and snippet
    3. Ask LLM: "does this source support this claim?"
    4. If no (or the check errors — fail closed): remove [N] from the sentence

    Only the [N] marker is stripped here. The article pipeline runs
    _strip_uncited_claims after assessment and re-verification.

    Loops until all citations verified or max_iterations reached.

    Args:
        text: The journal/paper text with [N] citation markers
        sources: List of dicts with citation, label, url and snippet. A marker
            without a readable snippet cannot be confirmed.
        settings: LyraSettings (uses default if None)
        max_iterations: Max verification passes (each pass may expose new issues)

    Returns:
        Verified text with only confirmed citations remaining
    """
    if settings is None:
        settings = _get_settings()

    # Strip unresolved [N - topic] placeholders before the verification loop.
    # These appear when a synthesis step couldn't assign a real number; leaving
    # them in the paper would leak placeholders into the published text and the
    # [N]-only audit regex would pass them through silently.
    prose, heading, references = split_artifact(text)
    placeholder_pattern = re.compile(r"[ \t]*" + _PLACEHOLDER_MARKER_RE.pattern)
    placeholder_hits = placeholder_pattern.findall(prose)
    if placeholder_hits:
        logger.warning(
            "[verifier] Stripping %d unresolved [N - topic] placeholder(s) from paper",
            len(placeholder_hits),
        )
        prose = placeholder_pattern.sub("", prose)

    # Build source lookup
    source_map: dict[int, dict] = {}
    for s in sources:
        source_map[int(s["citation"])] = s

    for iteration in range(1, max_iterations + 1):
        body_cites = _sentences_by_citation(prose)

        if not body_cites:
            logger.info("[verifier] No citations to verify")
            break

        logger.info(
            "[verifier] === Iteration %d: verifying %d unique citations ===",
            iteration,
            len(body_cites),
        )

        rejected_cites: set[int] = set()

        # Build tasks for all citations, run concurrently with semaphore cap
        async def _check_cite(cite_num: int) -> tuple[int, bool]:
            if cite_num not in source_map:
                logger.info("[verifier] [%d] not in source list — removing", cite_num)
                return cite_num, False

            source = source_map[cite_num]
            snippet = source.get("snippet")
            if not has_source_text(snippet):
                logger.warning("[verifier] [%d] has no source snippet — removing", cite_num)
                return cite_num, False
            for sentence in body_cites[cite_num]:
                supported, _ = await _verify_one_citation(
                    sentence=sentence,
                    cite_num=cite_num,
                    source_title=source.get("label", ""),
                    source_snippet=snippet,
                    source_url=source.get("url", ""),
                    settings=settings,
                    state=state,
                )
                if not supported:
                    return cite_num, False  # One failed sentence is enough to reject
            return cite_num, True

        semaphore = asyncio.Semaphore(_MAX_CONCURRENT)

        async def _capped_check(cite_num: int) -> tuple[int, bool]:
            async with semaphore:
                return await _check_cite(cite_num)

        ordered_cites = sorted(body_cites)
        results = await asyncio.gather(
            *[_capped_check(cn) for cn in ordered_cites],
            return_exceptions=True,
        )

        for ordered_cite, result in zip(ordered_cites, results, strict=True):
            if isinstance(result, Exception):
                # Fail CLOSED: an infrastructure error at the final gate must
                # not pass an unverified citation through to publish. Losing a
                # possibly-valid citation beats publishing an unverified one
                # (project rule: wrong citations are worse than nothing).
                logger.warning(
                    "[verifier] Citation [%d] check raised — rejecting: %s",
                    ordered_cite,
                    result,
                )
                rejected_cites.add(ordered_cite)
                continue
            cite_num, supported = result
            if not supported:
                rejected_cites.add(cite_num)

        if not rejected_cites:
            logger.info("[verifier] All %d citations verified — CLEAN", len(body_cites))
            break

        logger.info(
            "[verifier] Removing %d unverified citations: %s",
            len(rejected_cites),
            sorted(rejected_cites),
        )

        # Remove rejected citations from the PROSE only — never from the
        # References list itself. The old blanket regex was stripping the
        # leading `[N]` of every rejected reference-list entry too, which
        # glued the rest of the entry's title/URL onto the previous entry's
        # line. Run #12's references block ended up with only 5 of 47
        # entries carrying `[N]` markers; the other 42 became orphan text
        # appended to the survivors. The article generator prunes orphaned
        # references after verification.
        prose = re.sub(
            r"[ \t]*" + CITATION_MARKER_RE.pattern,
            lambda match: "" if int(match[1]) in rejected_cites else match[0],
            prose,
        )

        # Clean up the prose — preserve markdown structure (paragraphs,
        # headings, blank lines) and never touch the references tail.
        prose = re.sub(r" +([.,;])", r"\1", prose)  # " ." → "."
        prose = re.sub(r"  +", " ", prose)
        prose = re.sub(r"\n{3,}", "\n\n", prose)

    return prose + heading + references
