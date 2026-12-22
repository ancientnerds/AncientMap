"""How the lanes' agents use the shared Wikipedia cache and the web: one statement for every brief.

Diagnosis of the calibration teaser-2026-10-09 (Opus, 2026-10-09): the web verifiers read the site's
cached English Wikipedia article and nothing else - 17 of 20 known contradictions stand only on other
pages (an excavation report, a heritage register, a museum, a paper, another Wikipedia) - because the
brief told them to read the cache first and to fetch "at most a few requests per site". The cached
article is where a description or a card came from, so for a role that is meant to catch what is wrong
in it, it is never independent confirmation. The briefs of every lane that points an agent at
`wiki_cache/` take their rule from here, by role:

* `VERIFIER_RULE`: a verifier, a judge, an adversarial reviewer - any role that confirms or rejects a
  decision or a text. No cap on requests; the politeness stays.
  It carries `CONTRADICTION_RULE`: what a contradiction is (a reputable source that says something
  incompatible) and what it is not (rounding, an overlapping range, a compatible estimate, a naming
  convention); a claim on which reputable sources disagree is DISPUTED, never contradicted.
* `RESEARCHER_RULE`: a researcher or a writer - the cache stays the first reading, its text is not a
  second witness for the description that was written from it.
* `QUOTE_RULE`: what an agent that quotes a page does before it records the answer (a lane with a
  `check-answer` of its own that fetches the quoted pages says only `MARKER_NOTE`).
"""

from __future__ import annotations

import hashlib

#: How many agents that read the web may run at the same time, over all lanes. Until 2026-12-21 it was
#: 3: Wikimedia throttles this office IP from four parallel readers (2026-10-07) and every agent was a
#: client of its own. Now they all wait in one queue of one Wikimedia request a second
#: (`web_queue.py`), so the number no longer changes what Wikimedia sees; 12 keeps an agent's wait for
#: a page at a few seconds and the laptop's memory in hand. A chosen start, not a measured limit:
#: `web_store.py status` shows the queue and the refusals to raise it on.
MAX_PARALLEL_WEB = 12

#: Politeness, kept in every role: how a page is requested, never how many pages are read. Every page
#: is read through the machine's one store and queue (`web_store.py`), so no agent is a client of its
#: own. It is part of questions that are exported: `as_asked` below keeps the older ones provable.
POLITENESS = (
    "Read every web page with this command, from the repository root: "
    "./.venv/Scripts/python.exe scripts/remediation/web_store.py read --url '<url>' --find '<words>' "
    "'<other words>' - it prints the passages around the words, as the machine check reads them; "
    "without --find the start of the page (--max 20000 for more). All agents of this machine share "
    "its queue and each page is fetched once, so never request a page with curl or WebFetch, also "
    "where a prompt still names them; WebSearch finds pages. "
    "An HTTP 403 or 429 is a throttle and NEVER a finding: when the command says THROTTLED, run it "
    "again, and quote another page where a host refuses, before you call a source unreachable or a "
    "claim unverifiable."
)
#: The politeness of the questions exported from 2026-10-09 until the page store (2026-12-21).
POLITENESS_CURL = (
    "Request pages one at a time, with the project's User-Agent "
    "(curl -A 'AncientMapRemediation/1.0 (research; https://ancientnerds.com)'). "
    "An HTTP 403 or 429 is a throttle and NEVER a finding: fetch the page again yourself with curl, "
    "or quote another page, before you call a source unreachable or a claim unverifiable."
)

#: What a contradiction is, for every role that can call one. Diagnosis of calibration
#: teaser-2026-10-09b/c (2026-10-09): once the verifiers were told to look outside the cached article,
#: the web verifier falsely contradicted 7 of 20 recorded VERIFIED cards (Opus) and the adversarial
#: reviewer passed 13 of 25 clean cards (22 of 25 before the rule) - rounding, an overlapping range,
#: another compatible estimate, a naming convention and genuinely disputed claims were all called
#: contradictions. A contradiction needs a reputable source that says something incompatible.
CONTRADICTION_RULE = (
    "A CONTRADICTION is a reputable source - an excavation report, a heritage register, a museum or "
    "university page, a peer-reviewed paper, or a better-sourced Wikipedia article - that states "
    "something INCOMPATIBLE with the claim as it is worded: another date outside the claim's own "
    "hedge, another place, another count, another identity. These are NOT contradictions: a "
    "rounding (16.6 ha and 'about 17 hectares'), a range that overlaps the claim's, another "
    "estimate that the claim's own hedge ('about', 'possibly', 'by one estimate') already covers, a "
    "different spelling or naming convention (a surname with or without its second part, a "
    "transliteration), and the same fact in other words. Where reputable sources disagree among "
    "themselves about the claim (two dates, two functions, each held by one of them), the claim is "
    "DISPUTED, not contradicted: never report it as a contradiction - say that the sources "
    "disagree and name them, and use the verdict DISPUTED where your answer format has one (the "
    "text must then hedge the claim or drop it). The article the text came from is still never "
    "confirmation of anything."
)

#: For a role that confirms or rejects (verifier, judge, adversarial reviewer).
VERIFIER_RULE = (
    "The cached Wikipedia article is where the description or the card under test came from, so "
    "for you it is NEVER independent confirmation: a claim it repeats is not thereby checked. Read "
    "the WHOLE article for contradictions inside it (a number, date or name that the infobox, the "
    "lead and a later section state differently; a section that qualifies the lead). Before you "
    "decide SUPPORTED, or confirm, a number, date, count, size, superlative, name, a 'never', 'only', "
    "'still' or 'first', or a present-tense state, look for a page OUTSIDE that article that could "
    "contradict it: an excavation report or heritage register, a museum or university page, a "
    "scholarly paper, the other-language Wikipedias, the WebSearch tool. There is no cap on "
    "requests for this: read as many pages as the claim needs. "
    + CONTRADICTION_RULE
    + " "
    + POLITENESS
)

#: For a role that researches or writes (the cache is the first reading).
RESEARCHER_RULE = (
    "Read the site's cached Wikipedia text first, then go to the web for everything the question "
    "asks beyond it. The cached article is a reading aid and one witness: a description or card "
    "written from it is not confirmed by it, so a fact you rely on that stands only in that article "
    "has one source, and a fact the question asks you to establish needs a page from outside it. "
    + POLITENESS
)

#: The one fact about quoting that the cache hides (`opus_audit/quotes.normalise`).
MARKER_NOTE = (
    "A quote is checked by a machine against the LIVE page, which carries footnote markers such as "
    "[22] that the cached text drops; the check ignores such markers on both sides, so a quote copied "
    "from the cache or from the page as it stands is found."
)

#: For an agent that quotes a page and has no check of its own (`quote_check.py` is the lanes' check
#: on one page).
QUOTE_RULE = (
    MARKER_NOTE
    + " Before you record the answer, check each quote yourself with the lanes' own check: "
    "./.venv/Scripts/python.exe scripts/remediation/quote_check.py --url <url> --quote-file <file> "
    "(prints found / not found and, if not found, where the page differs); correct the quote from "
    "the page it names, never the finding."
)


#: Which rule a registered role (`roles.ROLES`) reads. A role is in exactly one set: a role that
#: confirms or rejects (the fact checkers, the web verifiers, the adversarial reviewers, the pilot
#: judge) or one that researches or writes. A role added to the registry is classified here before
#: a brief for it can be built - there is no default.
VERIFIER_ROLES = frozenset(
    {
        "fact_checker",
        "web_verifier",
        "card_fact_checker",
        "card_web_verifier",
        "wc_web_verifier",
        "adversarial",
        "card_adversarial",
        "image_adversarial",
        "pilot_judge",
    }
)
RESEARCHER_ROLES = frozenset({"field_researcher", "card_writer", "enrich_writer"})


#: The verifier's rule as those questions carry it.
VERIFIER_RULE_CURL = VERIFIER_RULE.replace(POLITENESS, POLITENESS_CURL)


class WebRuleError(ValueError):
    """A role that is in neither set of web rules: the rule it reads is not decided."""


def rule_for_role(role: str) -> str:
    """The cache and web rule of an agent that answers as `role`."""
    if role in VERIFIER_ROLES:
        return VERIFIER_RULE
    if role in RESEARCHER_ROLES:
        return RESEARCHER_RULE
    raise WebRuleError(
        f"role {role!r} has no web rule: add it to VERIFIER_ROLES or RESEARCHER_ROLES in web_rules.py"
    )


def as_asked(prompt: str, prompt_sha256: str) -> str:
    """A rebuilt question as it was exported: with the politeness of `prompt_sha256`, the hash the
    export's manifest names. A question from before the page store carries the curl wording; any other
    difference stays one, and the caller's own comparison refuses it."""
    earlier = prompt.replace(POLITENESS, POLITENESS_CURL)
    asked = hashlib.sha256(earlier.encode("utf-8")).hexdigest() == prompt_sha256
    return earlier if asked else prompt
