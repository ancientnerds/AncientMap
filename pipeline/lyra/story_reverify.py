"""Run the current web verifier over published stories, in waves.

Stories written before 2026-10-09 went through a verifier that corrected the
post alone and forbade attributing a claim to the video: in a sample of 40
public stories 27.5 % stated a disputed claim as fact and 32.5 % carried a
wrong fact or a contradiction between headline, key facts and post (SEO audit
2026-10-08). The owner decided on 2026-10-09 to re-run the stock in waves.

What a wave does with each story, by the verifier's verdict:

* CORRECTED - headline, key facts and post are replaced together, exactly as
  the live verifier does (tweet_verifier.apply_web_verdict). A new headline
  changes the slug; the old URL answers 301, since the page resolves by id.
* REJECT - NOT applied. The live cycle withdraws a rejected new story; a
  re-run does not withdraw a story that may be indexed and visited, because a
  mass withdrawal of indexed URLs cost search traffic on 2026-09-11. The
  verdict is journalled for a person to review.
* VERIFIED - nothing changes; journalled.

Every story a wave or a rollback changed is announced to IndexNow at the end,
under its new URL and its old one (which now answers 301). The hourly
orchestrator step announces only stories created or first verified in its
two-hour window, so a re-run's corrections never reached Bing: on 2026-10-09
Bing Webmaster Tools flagged a public story as never submitted.

Every story a wave touches gets one journal line in
/app/logs/story_reverify/journal.jsonl (logs/ on the host): the verdict, the
reason and the headline, facts and post before and after. A story in the
journal is never picked again, and --rollback ID puts its before-values back.
A dry run writes to dry_run.jsonl, changes nothing and marks nothing as done.

--reinstate ID ... takes stories that were withdrawn (significance 1) and that
Google still sends readers to: 72 such stories had 148 of 920 story clicks in
the 90 days to 2026-10-08, 56 of them withdrawn as "unverified" by the old
verifier (owner, 2026-10-11: "erst nachprüfen"). Each gets the current web
check; one that passes (VERIFIED, or CORRECTED and applied) is scored again by
the significance scorer and is public again only from significance 2. A REJECT,
an unusable correction or a scorer 1 leaves it withdrawn. The journal line
carries significance, category, speculative tag and score reason as well, so
--rollback withdraws a reinstated story again. The ids come from Search
Console, which the Lyra image cannot reach (no google-auth): pull them in the
API container (api.services.search_console) and pass them here.

--withdraw ID ... --reason TEXT takes public stories off the site by the
owner's hand: significance 1, so public_story_criteria (which needs 2) drops
them and the page answers 410 (owner, 2026-10-20: four junk stories, 7858,
5608, 4747 and 4755, found in the stats/SEO evaluation of 2026-10-19). Only a
story that is public right now can be withdrawn; any other id stops the whole
run before anything changes. The journal line keeps significance, category,
speculative tag and score reason, so --rollback ID makes the story public
again. "withdrawn" settles a story: no wave picks it, and --reinstate leaves it
alone unless --include-withdrawn names it on purpose - a web check that passes
says the story is true, not that it is worth a page, which is what the owner
judged.

Run inside the Lyra container (it mounts logs/ and has the MiniMax key):

    docker exec ancient_nerds_lyra python -m pipeline.lyra.story_reverify --limit 50
    docker exec ancient_nerds_lyra python -m pipeline.lyra.story_reverify --limit 20 --dry-run
    docker exec ancient_nerds_lyra python -m pipeline.lyra.story_reverify --rollback 6609
    docker exec ancient_nerds_lyra python -m pipeline.lyra.story_reverify --reinstate 6937 7278 --dry-run
    docker exec ancient_nerds_lyra python -m pipeline.lyra.story_reverify --withdraw 7858 --reason "junk" --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.database import NewsItem, NewsVideo, get_session
from pipeline.indexnow import page_url, paths_for, submit
from pipeline.lyra.config import _get_settings
from pipeline.lyra.significance_scorer import apply_rescore, score_item
from pipeline.lyra.tweet_verifier import apply_web_verdict, open_web_verifier, web_verify_item
from pipeline.news_visibility import is_public_story, public_story_criteria

logger = logging.getLogger(__name__)

JOURNAL_DIR = Path("/app/logs/story_reverify")
#: When the summary prompt that attributes a video's claims went live (deploy
#: 2556cc4, UTC): stories written since were born with it and need no re-run.
SUMMARY_FIX_LIVE = datetime(2026, 10, 9, 8, 42)
#: Outcomes that settle a story. A failed check or one without search results
#: settled nothing, so a later wave tries the story again. "withdrawn" is the
#: owner's own decision (--withdraw): settled, so neither a wave nor a plain
#: --reinstate brings the story back unasked.
SETTLED = (
    "corrected",
    "verified",
    "reject_held",
    "not_applied",
    "reinstated",
    "still_withdrawn",
    "withdrawn",
)

#: The fields a correction may change (and the sources the check appends): what a rollback restores.
FIELDS = ("headline", "facts", "post_text", "web_sources")
#: A reinstatement also rewrites the scorer's verdict, which a rollback puts back.
SCORE_FIELDS = ("significance", "news_category", "speculative_tag", "score_reason")
REINSTATE_FIELDS = (*FIELDS, *SCORE_FIELDS)
#: Alt-history channels first (owner: "zuerst Alt-Kanäle"): 10 of 25 of their
#: stories in the audit sample stated a disputed claim as fact, 1 of 15 of the
#: mainstream ones. Names as in pipeline/lyra/channels.json.
ALT_CHANNELS = (
    "Ancient Architects",
    "Curious Being",
    "Bright Insight",
    "Wandering Wolf",
    "MegalithomaniaUK",
    "Funny Olde World",
    "Universe Inside You",
    "Dark5 Ancient Mysteries",
    "UnchartedX",
    "Timeless with Fred Snyder",
    "One-eyed giant building walls",
    "Institute for Natural Philosophy",
    "Luke Caverns",
    "Matthew LaCroix",
    "Michael Button",
    "The Randall Carlson",
    "SPIRIT in STONE",
    "Pillars of the Past",
    "Earth Explorer",
    "GeoCosmic REX",
    "Brothers of the Serpent",
    "PraveenMohan",
    "Brien Foerster",
    "Anyextee",
    "Viking Superpowers",
    "Ancient Builders Project",
    "The Cosmic Summit",
    "The Archivist's Journal",
)


def _snapshot(item: NewsItem, fields: tuple[str, ...] = FIELDS) -> dict[str, Any]:
    return {f: getattr(item, f) for f in fields}


def announce(changed: list[tuple[int, str, str]]) -> int:
    """IndexNow for the stories a wave or a rollback changed: (id, headline
    before, headline after). Both URLs, because a new headline is a new slug
    and the old one now redirects; the archive hub follows, as in the hourly
    step. Returns the number of URLs sent."""
    if not changed:
        return 0
    stories = [(item_id, after) for item_id, _before, after in changed]
    stories += [(item_id, before) for item_id, before, after in changed if before != after]
    urls = [page_url(path) for path in paths_for(stories, [], [], [])]
    submit(urls)
    return len(urls)


def journalled_ids(journal: Path) -> set[int]:
    if not journal.exists():
        return set()
    entries = (
        json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line
    )
    return {e["item_id"] for e in entries if e["outcome"] in SETTLED}


def last_outcomes(journal: Path) -> dict[int, str]:
    """Each journalled story's latest outcome."""
    if not journal.exists():
        return {}
    entries = (
        json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line
    )
    return {e["item_id"]: e["outcome"] for e in entries}


def pick(session, limit: int, done: set[int], alt_first: bool) -> list[NewsItem]:
    """The next public stories no wave has touched: alt-history channels first,
    newest video first within each group."""
    from pipeline.database import NewsChannel

    rows = (
        session.query(NewsItem.id, NewsChannel.name)
        .join(NewsVideo, NewsItem.video_id == NewsVideo.id)
        .join(NewsChannel, NewsVideo.channel_id == NewsChannel.id)
        .filter(*public_story_criteria(), NewsItem.created_at < SUMMARY_FIX_LIVE)
        .order_by(NewsVideo.published_at.desc(), NewsItem.id.desc())
        .all()
    )
    ids = [r.id for r in rows if r.id not in done and (not alt_first or r.name in ALT_CHANNELS)]
    if alt_first and len(ids) < limit:
        ids += [r.id for r in rows if r.id not in done and r.name not in ALT_CHANNELS]
    chosen = ids[:limit]
    if not chosen:
        return []
    by_id = {i.id: i for i in session.query(NewsItem).filter(NewsItem.id.in_(chosen)).all()}
    return [by_id[i] for i in chosen]


def run_wave(limit: int, dry_run: bool, alt_first: bool = True) -> Counter[str]:
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    journal = JOURNAL_DIR / "journal.jsonl"
    out = JOURNAL_DIR / ("dry_run.jsonl" if dry_run else "journal.jsonl")
    settings = _get_settings()
    verifier = open_web_verifier(settings)
    if verifier is None:
        raise SystemExit("story_reverify: MiniMax is not configured (no MiniMax key)")
    outcomes: Counter[str] = Counter()
    changed: list[tuple[int, str, str]] = []
    with get_session() as session:
        for item in pick(session, limit, journalled_ids(journal), alt_first):
            before = _snapshot(item)
            status, result, detail = web_verify_item(item, verifier, settings)
            outcome = (
                apply_web_verdict(item, result, withdraw_on_reject=False)
                if result is not None
                else status
            )
            after = _snapshot(item)
            line = {
                "at": datetime.now(UTC).isoformat(),
                "item_id": item.id,
                "outcome": outcome,
                "reason": (result or {}).get("reason") or detail,
                "before": before,
                "after": {f: v for f, v in after.items() if v != before[f]},
                "dry_run": dry_run,
            }
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            if dry_run:
                session.rollback()
            else:
                session.commit()
                if line["after"]:
                    changed.append((item.id, before["headline"], after["headline"]))
            outcomes[outcome] += 1
            logger.info("story %s: %s", item.id, outcome)
    logger.info("IndexNow: %d URLs for %d changed stories", announce(changed), len(changed))
    return outcomes


def _reinstate_one(session, item: NewsItem, verifier, settings) -> tuple[str, str | None]:
    """Web check, then the scorer; returns (outcome, reason). Leaves the
    session dirty for the caller to commit or roll back."""
    status, result, detail = web_verify_item(item, verifier, settings)
    if result is None:
        return status, detail
    verdict = apply_web_verdict(item, result, withdraw_on_reject=False)
    if verdict not in ("corrected", "verified"):
        return "still_withdrawn", result.get("reason")
    score = score_item(session, item, settings)
    if score is None:
        return "rescore_failed", result.get("reason")
    if apply_rescore(item, score) < 2:
        return "still_withdrawn", score.get("reason")
    return "reinstated", score.get("reason")


def reinstate(item_ids: list[int], dry_run: bool, include_withdrawn: bool = False) -> Counter[str]:
    """Check withdrawn stories again; see --reinstate in the module docstring.
    A story the owner withdrew (latest journal outcome "withdrawn") is checked
    only with include_withdrawn."""
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    journal = JOURNAL_DIR / "journal.jsonl"
    out = JOURNAL_DIR / ("dry_run.jsonl" if dry_run else "journal.jsonl")
    settings = _get_settings()
    verifier = open_web_verifier(settings)
    if verifier is None:
        raise SystemExit("story_reverify: MiniMax is not configured (no MiniMax key)")
    done = journalled_ids(journal)
    if include_withdrawn:
        done -= {i for i, outcome in last_outcomes(journal).items() if outcome == "withdrawn"}
    outcomes: Counter[str] = Counter()
    changed: list[tuple[int, str, str]] = []
    with get_session() as session:
        for item_id in item_ids:
            item = session.get(NewsItem, item_id)
            if item_id in done or item is None or not item.post_text or item.significance != 1:
                logger.info("story %s: not a withdrawn story or already settled, skipped", item_id)
                outcomes["skipped"] += 1
                continue
            before = _snapshot(item, REINSTATE_FIELDS)
            outcome, reason = _reinstate_one(session, item, verifier, settings)
            settled = outcome in SETTLED
            after = _snapshot(item, REINSTATE_FIELDS) if settled else before
            line = {
                "at": datetime.now(UTC).isoformat(),
                "item_id": item.id,
                "outcome": outcome,
                "reason": reason,
                "before": before,
                "after": {f: v for f, v in after.items() if v != before[f]},
                "dry_run": dry_run,
            }
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            if dry_run or not settled:
                session.rollback()
            else:
                session.commit()
                if outcome == "reinstated":
                    changed.append((item.id, before["headline"], after["headline"]))
            outcomes[outcome] += 1
            logger.info("story %s: %s", item_id, outcome)
    logger.info("IndexNow: %d URLs for %d reinstated stories", announce(changed), len(changed))
    return outcomes


def withdraw(item_ids: list[int], reason: str, dry_run: bool) -> Counter[str]:
    """Take public stories off the site; see --withdraw in the module docstring."""
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    out = JOURNAL_DIR / ("dry_run.jsonl" if dry_run else "journal.jsonl")
    outcomes: Counter[str] = Counter()
    changed: list[tuple[int, str, str]] = []
    with get_session() as session:
        items = {item_id: session.get(NewsItem, item_id) for item_id in item_ids}
        refused = [
            f"{item_id} (no such story)"
            if item is None
            else f"{item_id} (not public: significance {item.significance}, "
            f"post_text {'set' if item.post_text is not None else 'missing'})"
            for item_id, item in items.items()
            if item is None or not is_public_story(item)
        ]
        if refused:
            raise SystemExit(
                "story_reverify: --withdraw takes only stories that are public now; "
                "nothing was changed. Refused: " + ", ".join(refused)
            )
        for item_id, item in items.items():
            before = _snapshot(item, SCORE_FIELDS)
            item.significance = 1
            line = {
                "at": datetime.now(UTC).isoformat(),
                "item_id": item_id,
                "outcome": "withdrawn",
                "reason": reason,
                "before": before,
                "after": {"significance": 1},
                "dry_run": dry_run,
            }
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
            if dry_run:
                session.rollback()
            else:
                session.commit()
                changed.append((item_id, item.headline, item.headline))
            outcomes["withdrawn"] += 1
            logger.info("story %s: withdrawn", item_id)
    logger.info("IndexNow: %d URLs for %d withdrawn stories", announce(changed), len(changed))
    return outcomes


def rollback(item_id: int) -> dict[str, Any]:
    """Put the before-values of the item's journal line back."""
    lines = [
        json.loads(line)
        for line in (JOURNAL_DIR / "journal.jsonl").read_text(encoding="utf-8").splitlines()
        if line
    ]
    entry = next(e for e in reversed(lines) if e["item_id"] == item_id)
    with get_session() as session:
        item = session.get(NewsItem, item_id)
        headline_now = item.headline
        for field, value in entry["before"].items():
            setattr(item, field, value)
        session.commit()
        announce([(item_id, headline_now, item.headline)])
    return entry["before"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--all-channels", action="store_true", help="no alt-history channels first")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--rollback", type=int, metavar="ITEM_ID")
    action.add_argument("--reinstate", type=int, nargs="+", metavar="ITEM_ID")
    parser.add_argument(
        "--include-withdrawn",
        action="store_true",
        help="--reinstate may check stories the owner withdrew with --withdraw",
    )
    action.add_argument("--withdraw", type=int, nargs="+", metavar="ITEM_ID")
    parser.add_argument("--reason", help="why --withdraw takes the stories off (journalled)")
    args = parser.parse_args()
    if args.rollback is not None and args.dry_run:
        parser.error("--rollback cannot run with --dry-run")
    if args.withdraw and not args.reason:
        parser.error("--withdraw needs --reason")
    if args.reason and not args.withdraw:
        parser.error("--reason belongs to --withdraw")
    if args.include_withdrawn and not args.reinstate:
        parser.error("--include-withdrawn belongs to --reinstate")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.rollback is not None:
        print(json.dumps(rollback(args.rollback), ensure_ascii=False, default=str))
        return
    if args.withdraw:
        print(dict(withdraw(args.withdraw, args.reason, args.dry_run)))
        return
    if args.reinstate:
        print(dict(reinstate(args.reinstate, args.dry_run, args.include_withdrawn)))
        return
    print(dict(run_wave(args.limit, args.dry_run, alt_first=not args.all_channels)))


if __name__ == "__main__":
    main()
