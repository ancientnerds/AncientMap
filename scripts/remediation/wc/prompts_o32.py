"""The frozen texts of lane WN's second contract (decision O32 of 2026-12-21): the writer's question,
the repair question, the verifier's and the judge's question, and the briefs of the four agents.

Why there is a second contract: both December pilots were rejected. The writer was told to prefer
Wikipedia while the verifier and the judge count the stored article as no confirmation; it stated one
page's figure as settled where others give another; and nothing could be repaired, only removed. The
texts of the first contract (`prompts.py`, `prompts_sonnet.py`) stay as they are: the runs exported
under them are rebuilt from them byte for byte. A run names its contract in `POPULATION.json`.

The verifier's and the judge's questions and all briefs are derived from the first contract's by exact
replacements, each of which must match (`prompts_sonnet._derive`). The examples in these texts are
invented; none is a sentence of the pilots, whose errors the new texts are measured on. Every text is
pinned by a byte hash in `tests/remediation/test_wn_o32.py`.
"""

from __future__ import annotations

import web_rules as WR

from wc import prompts as P
from wc import prompts_sonnet as P2

# ------------------------------------------------------------------ what writer and repairer share
#: The rules of evidence and of prose, one text for the writer and for the agent that repairs.
_RULES = """\
EVIDENCE
1. Two witnesses. Every number, date, century, count, distance and measurement, every superlative or \
"only", every origin of a name and every cause or purpose is written in one of three ways:
   (a) two independent pages state it, and the sentence quotes both. Wikipedia in all languages and \
Wikidata together are ONE witness; so are all pages of one institution; a page that copies or cites \
another page for the claim is no second witness.
   (b) one source states it: then the sentence itself says whose claim it is ("X dates the wall to \
...", "By X's count ..."), and "attributed_to" repeats that name exactly as it stands in the sentence. \
Name the scholar, excavation or institution the claim comes from, never Wikipedia or Wikidata.
   (c) otherwise it is left out. A text without a figure is better than a text with a doubtful one.
   Code refuses a sentence that holds a digit, a century or a millennium and does neither (a) nor (b).
2. Where reputable sources disagree, never give one side as settled: write the range that covers \
them, or both positions with who holds each. A hedge the source has ("probably", "is thought to") \
stays; what a source calls uncertain never becomes a fact.
3. Each sentence says only what its quotes say. Every name, attribution, relation and single word that \
says how, by whom or from what something was made is a claim and rests on a quote. No style or \
cultural label that no source gives.
4. Read the whole passage around each quote before you use it. Is it about this place, or about its \
surroundings, a neighbouring site, a namesake, the modern town, a museum? Is it about this phase of \
the place? Does a later paragraph qualify it? What was found in the area was not found at the site.
5. Reputable sources: excavation reports, scholarly publications, national and regional heritage \
registers, UNESCO, museums, universities, established reference works, Wikipedia and Wikidata. Never: \
ancientnerds.com; AI-generated aggregators (grokipedia, aroundus, mindtrip, evendo, wanderlog); \
Wikipedia mirrors (wikiwand, kiddle, dbpedia, alchetron, wiki2, everybodywiki, infogalactic, \
wikishire); code refuses them.
6. A quote is copied character for character from the page at its URL (only whitespace may differ), \
20 to 500 characters, 1 to 4 quotes per sentence. Code fetches every URL with a plain HTTP request (no \
JavaScript, no cookies, no login) and searches the page for the quote; a sentence with a quote it does \
not find is lost. These hosts refused our fetcher when tested: historicengland.org.uk, \
heritagegateway.org.uk, canmore.org.uk, britishmuseum.org, smarthistory.org, megalithic.co.uk - read \
them, but quote another page. Avoid scanned PDFs, Google Books, JSTOR, paywalls and cookie walls. Give \
the URL without tracking parameters, and as title the page's main heading exactly as it stands on the \
page (for a Wikipedia article its name): the title is published, and code looks for it on the page.

PROSE
7. Sentence 1 says what kind of place this is and where it lies, and nothing else: no date, no period, \
no figure, no distance, no superlative, no find. It calls the site by a name; give that same name in \
"name", exactly as it stands in the sentence. Use the name your sources use; it may be spelled \
differently from the stored one.
8. After it, the order a reader wants: what can be seen or was built, when, what was found or \
happened there, what is debated. One idea per sentence. The text is plain, neutral, connected English: \
each sentence follows from the one before it, and none is a list of unrelated facts.
9. Every sentence keeps its own subject. It names what it is about ("the northern gate", "the \
cemetery", the site's name); it never opens with a pronoun that points back (It, Its, This, These, \
They, Their, He, She, His, Her, There, Here), and "it" or "they" is not its subject right after its \
first comma. If any other sentence were taken away, this one must still be clear.
10. No filler: nothing about how important, fascinating or little known the place is, nothing about \
missing information, sources or research, no advice to visitors.
11. In your own words: a sentence that shares a run of {max_run} words or more with one of its quotes \
is refused. Each sentence is one sentence of {min_chars} to {max_chars} characters that opens with a \
capital letter or a digit and ends with . ! or ?. No citation marker like [1]: code adds them."""

# ------------------------------------------------------------------ the writer's question
#: `{leads}` is empty, or `LEADS_HEAD` with what the database already had (`leads.leads_block`).
WRITE_QUESTION = (
    """\
You write the description of one site of the Ancient Nerds archaeology database for its public page. \
You write it only from what reputable pages on the web say, and you research on the web yourself. \
Afterwards one agent checks every sentence against the web, and another judges the finished text; what \
they cannot confirm is not published. Being right comes first, then reading well. Length comes last.

THE SITE (identify it by these values; a namesake elsewhere is another site)
{site}
{leads}
BEFORE YOU WRITE
A. Make sure which place this is. Compare name, country, type and above all the coordinates with what \
a page describes. The linked article or item may be about something else: the modern town, the \
municipality, the wider region, a museum, a namesake.
B. Collect what your sources say, with the page for each statement.
C. Then look for a page that says something else. For every date, count, distance, measurement, \
superlative, name origin and cause you want to use, search for another source on the same fact: an \
excavation report, a heritage register, a museum or university page, the article in another \
language. If you find a disagreement, rule 2 applies. This step finds the errors that get a text \
rejected; do not skip it because two pages already agree.

"""
    + _RULES
    + """

LENGTH
{wanted_sentences} to {max_sentences} sentences when the sources carry them, never fewer than \
{min_sentences}. Do not stretch: a short text that is right is a good answer. If you cannot identify \
the site, or no reputable page supports {min_sentences} sentences about it, write none (see ANSWER).

ANSWER with exactly one JSON object and nothing around it (no code fence):
{{"site_id": "{site_id}", "name": "...", "sentences": [
  {{"text": "...", "quotes": [{{"url": "https://...", "title": "...", "quote": "..."}}], \
"attributed_to": null, "note": "..."}}
], "note": "..."}}
The sentences stand in reading order. "attributed_to" is null, or the name the sentence itself gives \
for whose claim it is. The "note" of a sentence says which quote carries which claim and what your \
search for a disagreement found; the last "note" says in one sentence what you searched. Every note is \
plain text of at most 600 characters. Without a supported text: {{"site_id": "{site_id}", "name": \
null, "sentences": [], "note": "what you searched and why nothing is supported"}}.
"""
)

#: What the database already had about the site, for the writer: an earlier text and the findings of
#: the offline review. Old texts hold errors, so nothing here counts as a source.
LEADS_HEAD = """
LEADS (what the database had about this site; they may be wrong and are NO evidence. Use them only to \
know where to look, and check each one as if you had never read it)
"""
LEADS_OLD = "An earlier text of this database, sentence by sentence:\n"
LEADS_FINDINGS = "What a review of the site's record noted:\n"

#: The same part of the question for a text that replaces one on the page (decision O34).
REPLACES = """
YOUR TEXT WOULD REPLACE ONE THAT IS ON THE PAGE NOW ({reason}). It takes its place only if, after both \
checks, at least {bar} of your sentences stand: a text has no fewer than {least}, and no fewer than the \
old one has without a finding, because a visitor must not lose by the change. Sentences of the old text \
without a finding: {sound}. So look for what is sound in the old text in your own \
sources and say it, right and in your own words, and set right what is wrong in it. Where your sources \
carry more than {bar} sentences, write one or two more, within the limit of the rules. A sentence that only fills the count is worse \
than a shorter text: the old one then stays.
"""

# ------------------------------------------------------------------ the repair question
#: One question per site whose text drew an objection. `{after}` says who read it last.
REVISE_QUESTION = (
    """\
You repair the description of one site of the Ancient Nerds archaeology database before it is \
published on its public page. Another agent wrote it from web pages; {after} read it and objected to \
some of it. You settle each objection from your own research on the web and leave the rest of the text \
as it is. A new agent then checks the text again; what it cannot confirm is not published, and there \
is no further repair of the same kind.

THE SITE (identify it by these values; a namesake elsewhere is another site)
{site}

THE TEXT (called "{called}" in it; below each sentence its quotes)
{sentences}

THE OBJECTIONS (S<n> is the sentence; "found" means code found the objector's quote on that page)
{objections}

HOW TO SETTLE AN OBJECTION
Open the objector's page and read around the quote; then look for further sources on the same fact. The \
objector may be wrong, or right about one word only. Then do exactly one of these with every objected \
sentence:
- "revise": write it so that it is true. Correct the fact; or give the range or both positions where \
sources disagree; or say in the sentence whose claim it is; or take out the doubtful piece and keep the \
rest; or put another supported fact about this site in its place. A wording the objector proposes is a \
lead, not a quote: use it only if your quotes carry it. If the sentence was right as it stood, keep its \
words and give at least one NEW quote that answers the objection.
- "delete": take it out, when nothing true and useful can be said in its place.
A direct neighbour of an objected sentence may be changed with "adjust", only so that the text still \
reads as one: a referent named, a connection restored. No other sentence is touched, and code puts \
every unnamed sentence back word for word. Only where an objection is to the text as a whole may you \
change any sentence.

"""
    + _RULES
    + """

LENGTH
The repaired text has {min_sentences} to {max_sentences} sentences, and one of them names the site. \
Read it once from start to end as a visitor of the page would, without the deleted sentences. If it \
cannot be brought to {min_sentences} supported sentences, withdraw it (see ANSWER).

ANSWER with exactly one JSON object and nothing around it (no code fence):
{{"site_id": "{site_id}", "withdraw": false, "name": "...", "changes": [
  {{"n": 1, "action": "revise", "text": "...", "quotes": [{{"url": "https://...", "title": "...", \
"quote": "..."}}], "attributed_to": null, "note": "..."}},
  {{"n": 2, "action": "delete", "text": null, "quotes": [], "attributed_to": null, "note": "..."}}
], "note": "..."}}
Only changed sentences are listed, by their number S<n>, ascending; every objected sentence is among \
them. "name" is what the repaired text calls the site, as sentence 1 has it. "quotes" holds every quote \
the new sentence rests on, old ones included. "attributed_to" is null, or the name the sentence itself \
gives for whose claim it is. Each "note" says how the change settles the objection; the last one says \
what you searched. Every note is plain text of at most 600 characters. To withdraw the text: \
{{"site_id": "{site_id}", "withdraw": true, "name": null, "changes": [], "note": "why"}}.
"""
)
#: Who read the text before this repair (`{after}`), by the repair's place in the chain.
AFTER = {"verify": "a verifier", "judge": "the judge of the finished text"}

# ------------------------------------------------------------------ the verifier's question
#: What makes a claim wrong for the verifier: the judge's rule, so that the two no longer differ (six
#: of the seven sentences the second pilot's judge found wrong had passed a verifier).
_DISPUTED = (
    WR.CONTRADICTION_RULE
    + " This answer format has no DISPUTED: a claim on which reputable sources "
    "disagree, given as settled, is WRONG, with the quote of the source that disputes it. A sentence "
    "that gives the range, both positions, the hedge the sources share, or that says whose claim it is "
    "and reports that claim correctly, can be SUPPORTED although others disagree. "
)
VERIFY_QUESTION = P2._derive(
    P2.VERIFY_QUESTION_WN,
    (
        "A sentence you do not confirm is removed; nothing is ever added or rewritten.",
        "A sentence you do not confirm is not published as it stands: it goes back to a writer with "
        "your objection, or it is removed.",
    ),
    (
        "UNSUPPORTED (some claim is supported by no such source you found) or WRONG (a source "
        "contradicts a claim; give that quote).",
        "UNSUPPORTED (you searched for support and for a contradiction, and no such source states some "
        "claim either way) or WRONG (a reputable source contradicts a claim as the sentence words it, "
        "or disputes a claim the sentence gives as settled; give that quote).",
    ),
    (
        "a quote torn from its context supports nothing.\n",
        "a quote torn from its context supports nothing - ask whether the passage is about this site "
        "or about its surroundings, a namesake, the modern town or a museum. For every number, date, "
        "count, distance and measurement look for another source on the same fact before you decide.\n"
        "- What counts as wrong. " + _DISPUTED + "\n"
        "- proposed: for each sentence you do not call SUPPORTED, the whole sentence as the sources "
        "you read support it (corrected, hedged, given as a range or attributed), or null when they "
        "support nothing in its place; null for a SUPPORTED sentence.\n",
    ),
    (
        "(they are removed; what remains is published only if a verifier confirms it, else the whole "
        "description is cleared); when coherent is true, an empty list. If you cannot name them, give "
        "an empty list with coherent false: the whole description is cleared.",
        "(they are repaired or removed); at least one. When coherent is true, an empty list.",
    ),
    (
        '"verdict": "SUPPORTED", "quotes": [], "note": "..."}}], "coherent": true, "broken": []',
        '"verdict": "SUPPORTED", "quotes": [], "proposed": null, "note": "..."}}], "coherent": true, '
        '"broken": []',
    ),
)

# ------------------------------------------------------------------ the judge's question
JUDGE_QUESTION = P2._derive(
    P2.JUDGE_QUESTION_WN,
    (
        "and a second agent verified it; the sentences below marked KEPT are what the site page will "
        "show, each with the quotes the writer gave.",
        "and a second agent verified it; the sentences below marked KEPT are what the site page will "
        "show, each with the quotes the writer gave. Only the sentences you call SUPPORTED are "
        "published, so a doubt you do not state goes live.",
    ),
    (
        "stated with that hedge, it can be SUPPORTED.",
        "stated with that hedge, as a range that covers the sources, with both positions, or as the "
        "claim of the source it names and reports correctly, it can be SUPPORTED.",
    ),
    (
        'The closing "note" names which of (a) to (e) fails, or says that none does.',
        'The closing "note" names which of (a) to (e) fails, or says that none does.\n'
        "Then read the text once more without every sentence you did not call SUPPORTED, because that "
        'is what would be published. "coherent_without" is true when what is left still reads as one '
        "description of this site under (a) to (e): it says which place it is about, and no phrase "
        'points at something that is gone. When every sentence is SUPPORTED it is the same as "coherent".',
    ),
    (
        '"coherent": true, "note": "..."}}',
        '"coherent": true, "coherent_without": true, "note": "..."}}',
    ),
)

# ------------------------------------------------------------------ the briefs
#: Every agent's name holds its run: an agent that wrote, verified or judged a text in one run is
#: refused as the verifier of its repair, and two batches of two runs would otherwise share a name.
WRITE_BRIEF = P2._derive(
    P2.WRITE_BRIEF,
    (
        "2. Research the site on the web and write the description, exactly as the prompt asks.",
        "2. Research the site on the web, search for what disagrees with it, and only then write the "
        "description, exactly as the prompt asks.",
    ),
    (
        "a sentence too close to its quote, a sentence that opens with a pronoun - and check again.",
        "a sentence too close to its quote, a figure on one witness, a sentence that opens with a "
        "pronoun - and check again.",
    ),
)
REVISE_BRIEF = P2._derive(
    P2.WRITE_BRIEF,
    (
        "You are {family} writer {batch} of the Ancient Nerds web-sourced descriptions (lane WN). ",
        "You are {family} repairer {batch} of the Ancient Nerds web-sourced descriptions (lane WN). ",
    ),
    (
        "2. Research the site on the web and write the description, exactly as the prompt asks.",
        "2. Settle every objection from your own research on the web and change only what the prompt "
        "lets you change. Do not defend the text and do not give in to an objection your sources "
        "refute.",
    ),
    (
        "If no page you can quote supports {min_sentences} sentences, answer with no sentences.",
        "If the text cannot be brought to {min_sentences} supported sentences, withdraw it.",
    ),
    (
        "report how many answers you recorded and how many sentences you wrote and how many sites you "
        "left without any.",
        "report how many answers you recorded, how many sentences you revised, adjusted and deleted, "
        "and how many texts you withdrew.",
    ),
)
VERIFY_BRIEF = P2._derive(
    P.VERIFY_BRIEF,
    (
        "one that states one side as settled is not (UNSUPPORTED, or WRONG where a reputable source "
        "contradicts it as worded).",
        "one that states one side as settled is WRONG, with the quote of the source that disputes it.",
    ),
    (
        "3. Write your answer - only the JSON object the prompt specifies",
        "   f. Your objection is what the repairer works from. Its note names the claim that fails and "
        'why; "proposed" gives the sentence your sources support, or null.\n'
        "3. Write your answer - only the JSON object the prompt specifies",
    ),
)
JUDGE_BRIEF = P2._derive(
    P.JUDGE_BRIEF,
    (
        "of the pilot of the Ancient Nerds sentence check (lane WC).",
        "of the Ancient Nerds web-sourced descriptions (lane WN).",
    ),
    (
        "find what it referred to in the old text. If that stood in a dropped sentence or in a cut "
        'piece, "coherent" is false, however naturally the phrase still reads.',
        "find what it refers to. If that stood in a dropped sentence, "
        '"coherent" is false, however naturally the phrase still reads. Do the same a second time for '
        '"coherent_without", with every sentence you did not call SUPPORTED taken out.',
    ),
)
