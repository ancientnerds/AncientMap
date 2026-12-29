"""Stage 1a: named places in published research papers, grounded.

One model call per ~8,000-char window. Every string the model returns
is located in the window by the code
before it becomes a mention; see pipeline.lyra.prospector.mentions.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.lyra.minimax_shared import structured_llm_call
from pipeline.lyra.prospector.corpus import PaperUnit, harvest_wiki_urls, mask_paper, windows
from pipeline.lyra.prospector.mentions import (
    MENTION_SCHEMA,
    GroundingStats,
    Mention,
    ground_mentions,
)
from pipeline.lyra.prospector.wiki import enwiki_title_from_url

logger = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "prospector_mentions.txt"
# No thinking override: MiniMax-M3.1-Flash rejects `{"type": "disabled"}` with
# HTTP 400 ("requires adaptive thinking", error 2013 — probed 2026-10-03), so the
# extraction runs on the model default, which is adaptive. That costs more
# reasoning tokens than the old lean mode and buys the richer extraction M3.1
# returns; the budget guard below is what keeps a run from running away.
MAX_OUTPUT_TOKENS = 3000
# Above this share of ungroundable strings the model (or the prompt) has
# drifted; ship nothing rather than degraded cards.
ABORT_REJECT_RATE = 0.15

EXTRACTOR_TAG = "prospector_mentions_v1"


class BudgetExhausted(RuntimeError):
    """The run's token or call budget is spent; commit what exists and stop."""


@dataclass
class Budget:
    """Hard stops, as code. Decremented from real response usage."""

    max_tokens: int
    max_calls: int
    tokens_used: int = 0
    calls: int = 0

    def charge(self, usage: dict) -> None:
        self.calls += 1
        self.tokens_used += sum(int(v or 0) for v in usage.values())

    def check(self) -> None:
        if self.calls >= self.max_calls:
            raise BudgetExhausted(f"call cap reached ({self.max_calls})")
        if self.tokens_used >= self.max_tokens:
            raise BudgetExhausted(f"token budget spent ({self.tokens_used}/{self.max_tokens})")


@dataclass
class PaperExtraction:
    unit: PaperUnit
    mentions: list[Mention]
    cited_titles: list[str]  # enwiki titles from the reference list, free hard keys
    stats: GroundingStats = field(default_factory=GroundingStats)
    windows: int = 0


def extract_window(system: str, text: str, *, budget: Budget, temperature: float) -> list[dict]:
    """Only an explicit empty list means the model found no places.

    Completing a slice marks its stories read. A partial paper with evidence
    in another window would also be skipped by the next run.
    """
    budget.check()
    usage: dict = {}
    parsed = structured_llm_call(
        system,
        text,
        MENTION_SCHEMA,
        MAX_OUTPUT_TOKENS,
        temperature=temperature,
        usage=usage,
        coerce=False,
    )
    budget.charge(usage)
    raw = parsed.get("mentions")
    required = MENTION_SCHEMA["properties"]["mentions"]["items"]["required"]
    if not isinstance(raw, list) or not all(
        isinstance(item, dict) and all(isinstance(item.get(key), str) for key in required)
        for item in raw
    ):
        raise RuntimeError("Prospector received a missing or invalid mentions list")
    return raw


def check_grounding(stats: GroundingStats, label: str) -> None:
    if stats.reject_rate > ABORT_REJECT_RATE:
        raise RuntimeError(
            f"[{label}] grounding reject rate {stats.reject_rate:.0%} "
            f"({stats.rejected}/{stats.emitted}) exceeds {ABORT_REJECT_RATE:.0%} — aborting"
        )


def extract_paper(unit: PaperUnit, *, budget: Budget, temperature: float) -> PaperExtraction:
    """Extract grounded mentions from one paper.

    Raises BudgetExhausted mid-paper; the caller commits nothing for a paper
    it did not finish (evidence must be complete per unit or absent).
    Raises RuntimeError when the grounding reject rate exceeds the abort
    threshold — that is a drift alarm, not a data condition.
    """
    masked, refs = mask_paper(unit.text)
    cited = [t for t in (enwiki_title_from_url(u) for u in harvest_wiki_urls(refs)) if t]
    system = PROMPT_PATH.read_text(encoding="utf-8")
    stats = GroundingStats()
    mentions: list[Mention] = []
    wins = windows(masked)

    for w in wins:
        raw = extract_window(system, w.text, budget=budget, temperature=temperature)
        mentions.extend(ground_mentions(raw, w.text, w.abs_start, unit.text, stats))

    check_grounding(stats, unit.slug)
    logger.info(
        "[PROSPECTOR] %s: %d windows, %d emitted, %d grounded, %d rejected, %d cited titles",
        unit.slug,
        len(wins),
        stats.emitted,
        len(mentions),
        stats.rejected,
        len(cited),
    )
    return PaperExtraction(unit, mentions, cited, stats, len(wins))
