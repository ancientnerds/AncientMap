# Lane WC: the sentence check of the March descriptions that stay

Owner decision **O5 of 2026-09-26** (`output/remediation/FINISH_PLAN_2026-09-26.md`): "Satzweise
prüfen und kürzen" - every curated description that is still the 2026-03 AI text after the Phase-4
runs is checked sentence by sentence by Opus agents against sources on the web. A supported sentence
stays (still marked as AI text), a contradicted or unsupported one goes, one unsupported clause may
be cut out of an otherwise supported sentence, and a description with nothing left is cleared.

**Every kept text is verified before it is built** (2026-09-27, owner decisions O5 and O2: every
published sentence must be correct). Both pilots of 2026-09-27 failed the sealed judge gate on
single items - a single checking pass lets about one error in 50-60 kept sentences through, and the
gate allows none - so, as in lane WB (`CARD_DESCRIPTIONS.md` 2.1), an independent Opus agent
verifies the kept text of every site (`verify`), a sentence it does not confirm is dropped, and a
text a drop changed is verified once more by a new agent (`verify2`) or cleared (section 2, "The
verification"; section 10).

The code:

| file | what |
| --- | --- |
| `scripts/remediation/phase4/wc4.py` | the deterministic core, pure: the sentences, the trim, the pronoun rule, the verification (`run_verification`, `apply_verification`, `verification_problems`), the composed text and citations, the check record, the raw_data, the invariants, the journal-evidence re-check |
| `scripts/remediation/wc/prompts.py` | the frozen texts: the check question, its re-ask block, the verifier's question, the judge's question, their briefs (byte-pinned in `tests/remediation/test_wc.py`) |
| `scripts/remediation/wc/answers.py` | the strict answer parsers (check, verify, judge), the fetcher (`requests`, User-Agent `AncientMapRemediation/1.0 (research)`), the quote check with the mirror and title rules |
| `scripts/remediation/wc/cli.py` | the commands below |
| `scripts/remediation/phase4/write4.py` group **WC** | the journalled write (`plan_wc`, `load_wc_plan` - which refuses a plan whose sites lack a passed verification -, WC's rules in `validate_rows`, guard 3's clear tests, invariants 5-6) |
| `output/remediation/tools/write_gate4.py --group WC --wc-plan` | the gate: dry, rehearse, apply in steps of at most 100 sites, accept |
| `output/remediation/tools/verify_writes4.py --lane p4wc` | the step's acceptance, from the database and the journal alone |
| `scripts/remediation/phase4/revert4.py --stamp-like 'phase4wc:...'` | the way back |

Tests: `tests/remediation/test_wc.py`, `tests/remediation/test_wc_verify.py` (the verification),
`tests/remediation/test_phase4_wc_write.py`, `tests/api/test_wc_disclosure.py`, the SSR case in
`ancient-nerds-map/src/seo/__tests__/render.test.tsx`; mutation cases `WC_MUTATIONS` and
`WC_VERIFY_MUTATIONS` in `scripts/remediation/phase3/mutation_sweep.py` (run with the label
substring `"wc "`; the verification's alone with `"wc verify"`).

## 1. The population (measured)

Every curated site (`source_id = 'ancient_nerds'`) that is not retired, carries a description, and
whose description is neither a Phase-4 text (a full W/S/T/R provenance) nor one lane WC checked
before. Each is asked under its marking (`wc4.old_marking`):

- `L` - lane L's provenance: a March text, marked;
- `march-unmarked` - no marking, but lane L's own rule (`legacy4.legacy_provenance`: the text differs
  from the pre-March snapshot `d4526691`) says the March chain wrote it - a site whose P4 write a
  revert took back gets its pre-lane-L `raw_data` back. The checked text then **gains** lane L's
  marking, so a published March text never goes out without the AI footnote;
- `unclaimed` - HUMAN_ONLY D7: the text is the pre-March one, or the site is not in the snapshot.
  Checked alike; it claims no AI origin before or after. That these are in the lane is the owner's
  O9 decision on D7 (`output/remediation/HUMAN_ONLY_DECISIONS_2026-09-26.md`, D7: "Satz für Satz
  prüfen und kürzen. Die Provenienz lautet 'Herkunft unbelegt, satzweise geprüft', eine
  März-KI-Herkunft wird nicht behauptet. Ausführung: WC"): the check record says "checked sentence
  by sentence", and no provenance is written.

Listed and never asked, each under its reason in `POPULATION.json`: `retired`, `no-description`,
`phase4-text`, `checked-before`, `provenance-unreadable`, `provenance-hash-differs` (D4 already
fails), `not-splittable`, `excluded`, `earlier-run`.

**Measured 2026-09-26 01:16 UTC**, read-only, with the lane's own read and classification (`cli.py
read` - the one SELECT `cli.WC_SQL` through `write_stage.run_sql`, 5,004 rows, sha256
`ad390ebe...f47b5` - then `cli.population` offline), **before** WA's mass run:

| | sites |
| --- | --- |
| asked | **3,937** (L 3,923; unclaimed 14: 8 same-as-snapshot, 6 not-in-snapshot; march-unmarked 0) |
| listed `phase4-text` | 989 |
| listed `retired` | 78 |
| sentences asked | 15,133 (median 4 per site, at most 8; 1,671 texts carry markers) |

**Re-measured 2026-09-26 09:24 UTC** the same way (fix round): the read's 5,004 rows hash to the
same `ad390ebe...f47b5`, so nothing curated moved since 01:16 and the population is unchanged -
3,937 asked (L 3,923; unclaimed 14: 8 same-as-snapshot, 6 not-in-snapshot, 12 of them with a NULL
`raw_data`), 15,133 sentences, 989 `phase4-text`, 78 `retired`. WA's mass run has not written yet.

WA (Phase 4 scope v3) rewrites part of these first; the lane plans from a **fresh read** after WA's
last accepted step, so every site WA wrote leaves by itself (`phase4-text`).

Dry exercise over all 3,937 real texts (no model, no network, 2026-09-26): with every sentence kept,
every one dropped, and every other one kept, each text composes, its check record and raw_data hold
every invariant (`wc4.wc_problems`), and the composed text re-splits into exactly its kept sentences.

## 2. The contract

**The sentences** (`wc4.checked_sentences`). The stored text without its `[N]` markers (the
frontend's `stripCitations` shape) is split by Phase 4's splitter (`phase4/sentences.split_source` ->
`pipeline.lyra.text_sentences.split_sentences`), numbered from 1. Where the shared splitter ends a
sentence after an abbreviation it does not know - measured: "Rev." (2), "Col." (2), "Lt." (1),
"cal." (2), "(no." (1), in 7 sites - the piece is joined to the next (`JOIN_AFTER`). The shared
splitter is not changed: it is Phase 4's parity-tested split and Lyra's.

**One question per site** (`prompts.CHECK_QUESTION`): the site's stored values to identify it (not
evidence), the numbered sentences, and for each sentence exactly one of

- `KEEP` with 1-4 verbatim quotes that together support every claim;
- `KEEP_TRIMMED` with one exact piece to remove and 1-4 quotes that support everything that stays;
- `DROP` `contradicted` (with the contradicting quote) or `unsupported` (no quote).

Sources: reputable and independent (Wikipedia in any language, UNESCO, registers, museums,
universities, excavation reports, scholarly works). Refused by code before anything is fetched
(`phase4/licences.deny_family`): ancientnerds.com, the AI aggregators, the Wikipedia mirrors, the
blocked domains; a URL with `utm_` parameters.

**The quote check** (`answers.quote_outcomes`), on pages the import fetches itself (section 3): the
quote verbatim on the page (`opus_audit/quotes.py`, whitespace-normalised, the Opus re-verification's
check unchanged); **not** on a non-Wikipedia page that shares a run of 25 words with the checked
description (a copy of our own text, the Phase-4 mirror rule); and the quote's **title** must stand
in the page's text (its heading - the title is published in the citation list, so no invented or
tab-title form reaches it). A kept sentence counts only when every quote it gives passes; a DROP
counts as given. A sentence that does not count - or every asked sentence of an answer out of
shape - is **re-asked once** (round 2, with what failed); after that it is dropped as `unverified`.

**The trim** (`wc4.trim`). The mass run has no judge, so code is the guard against a trim that
publishes new text under a quote of the old sentence. The piece:

- occurs exactly once and is not the whole sentence;
- begins and ends between words (`cuts_token`: letters and digits joined by a hyphen, an apostrophe
  or a number's separator are one token - `3,500`, `2.5`, `Hal-Saflieni`): never `5` out of `3500`,
  never ` c. 3000 BC` out of `c. 3000 BCE`;
- is no bare modifier or hedge frame (`bare_modifier`: nothing left once the V4 list's words, the
  reporting words and the frame words are out - `probably `, ` not`, `only `, `It is believed that `,
  `, it is said,`, `It is uncertain whether `);
- takes no qualifier off what stays (`qualifier_problem`): no word that puts the sentence under a
  telling or into doubt, anywhere (according to, legend, tradition, myth, folklore, V4's refutation
  words - disputed, uncertain, unknown, attributed, ...); a reporting word (believed, thought, said,
  claimed, reportedly, considered, ...) only as the inner clause of its own figure - neither opening
  nor closing the sentence, followed in the piece by `to <claim>` or an adverb's claim and a number
  or date (`, believed to date to about 10,000 BC,`); a negation only with the rest of its clause
  (`, not a tomb,`), and never a piece inside the clause of a negation that stays (" by Evans" out of
  "never excavated by Evans");
- takes no end of a sentence stored without its final mark (4 of 15,133).

The capital is restored when the piece opened the sentence, and the rest has no problem of
`sentence_problems` (length >= 25, opens with a capital or digit, ends with . ! or ? - the two halves
of `is_complete_sentence` asked apart, `text_sentences.opens_like_a_sentence` /
`ends_like_a_sentence` -, not garbled, no double space, no space before punctuation, no dangling
punctuation, balanced parentheses) that the sentence did not already have: a stored `Židovar ...`
that lacks an ASCII capital must still keep its final mark. A clause may go with its own hedge
(` (c. 3000 BC)`, `, dated to approximately 10,000 BC,`): 2,476 of the 15,133 sentences (16.4 %) carry
a hedged number, the March texts' commonest invention, and Phase 4's stricter rule (no span with any
such word) could only drop those sentences whole. The qualifier rules narrow the trims of few
sentences (measured on the same read: a negation in 238, a refutation word in 198, a sentence frame
in 311, a reporting word in 624); a trim they refuse is a DROP. What code cannot read - a trim that
keeps a grammatical sentence but changes its meaning otherwise - stays the agent's (rule 5 of the
question) and is measured by the pilot's judge (`coherent`).

**The pronoun rule** (`wc4.follow_drops`): a kept sentence that leans on the sentence before it
(`sentences.leans_on_predecessor`, Phase 4's V6 reading) goes when that one goes (`leans-on-dropped`).

**The verification** (`wc4.run_verification`, `wc4.apply_verification`; 2026-09-27). After every
check round is imported and before the build, every site whose check kept a sentence goes to an
independent Opus verifier - a different agent than the checker of that site - in batches of 5
(10 for a run exported after 2026-10-09: `--batch-size`, recorded in the round) sites (stage `verify`, batches `verify-NNNN`). The question (`prompts.VERIFY_QUESTION`) is the
pilot judge's, applied to the **kept text as it will be published**: the kept sentences in order as
K1..Km with the trims applied, the old sentence each piece was cut from, the checker's verified
quotes, and the dropped sentences as context only (what a kept sentence may have referred to), never
judged. The answer is the judge's shape for the kept sentences (`answers.parse_verify`: each
SUPPORTED, UNSUPPORTED or WRONG - a WRONG with a quote - and `coherent`) plus `broken`: the K
numbers whose reference or meaning broke, ascending, empty when the text is coherent. The import
checks every quote by machine on pages it fetches itself (`answers.check_quotes`, into
`<run>/verify/pages/`) and records the outcome; it does not change a verdict. Per sentence and site:

- SUPPORTED: the sentence stays;
- UNSUPPORTED or WRONG: the sentence is dropped (`verify-unsupported`, `verify-wrong`) - a WRONG
  also when code did not find its quote: a contradiction is never waved through as merely unproven;
- coherent false: every sentence the verifier named in `broken` is dropped (`verify-incoherent`); an
  incoherent text with no sentence named - the verifier could not name the broken reference - is
  cleared (every kept sentence `verify-cleared`);
- then the pronoun rule again: a kept sentence that leans on a sentence the verifier dropped goes.

Dropping never re-adds text. A dropped sentence can break what stays (the Nyons case of pilot 2), so
**a text a drop of `verify` changed and that still keeps a sentence** goes once more to a new agent
(stage `verify2`, batches `verify2-NNNN`), on the text as it now stands: coherent and every sentence
SUPPORTED keeps it; anything else clears the site (`verify-cleared`). There is no third round. A
site ends `verified`, `cleared` or - when its check kept nothing - `nothing-kept`
(`wc4.VerifyStatus`). The import refuses a verifier whose name checked the site (any check round)
or verified it in round 1 (`cmd_verify_import`), and `wc4.verification_problems` refuses such a
record again wherever it is read (section 8 says what that comparison can and cannot see).
`build` is refused while a verification round is due and composes the text from the verified
decisions; a site with nothing left is cleared as before.

**The data ties every verification to the text it showed** (the review of 2026-09-27; lane WB's
card tie, `CARD_DESCRIPTIONS.md` 2.1): `verify-import` records per site the sentence numbers the
question showed (`shown`), the sha256 of the text they compose as published, markers included
(`text_sha256`), and the question's `prompt_sha256`. `wc4.run_verification` reads a round only over
the text it recorded: a check that composes another text under it is refused ("the check moved
after the verifier answered") by `build`, by `wc4.verification_problems` (the plan loader, the
plan's rules) and by the acceptance. `build` also rebuilds every round's question from the site's
state at that round and compares it with `prompt_sha256`, so a replaced quote that leaves the text
as it was is refused too. The commands cannot move a check under a verifier: `import` imports a
check round once, and no check round once a verification round is exported - a check answered
again is a new run.

**The text** (`wc4.compose`, `wc4.with_markers`): the verified kept sentences in order, joined by
one space, each with one `' [n]'` per distinct page of its verified quotes, ascending, numbered by
first use across the text: in front of the final `. ! ?` (Phase 4's edit 5); after a closing
quotation mark or bracket that follows it (`of the City." [1]`); and for a sentence without final
punctuation (4 of 15,133, all a text's last sentence) the markers and a full stop - the one
character code ever adds. `description_citations` is rebuilt from exactly those pages:
`{n, url, title, domain}`.

**The raw_data** (`wc4.written_raw_data`): the old object without `description_citations`,
`_description_provenance`, `_description_check`; for a kept text the new citations, the check record
and - for a March text (`L`, `march-unmarked`) - lane L's provenance hashing the new text. Every
other key stays as it was. Nothing kept: the description is NULL, none of the three keys remains,
and `raw_data` is NULL when nothing else is left. A site whose `raw_data` was NULL already (12 of the
14 unclaimed texts on 2026-09-26) is cleared by its description row alone: NULL over NULL is no
change, and the plan's rules refused the whole batch for such a row before the fix round.

**The check record** `raw_data._description_check` (`wc4.DescriptionCheck`, v2 since 2026-09-27;
no v1 record was ever written - production held none, read-only, that day): `run`, `checker`
(`model4.AI_SYSTEM`, the Opus handoff's), `checked_sha256` (the stored March text that was asked),
`kept` of `of`, `trimmed`, per sentence `{n, verdict, reason, cites, quote_sha256}` (a reason may be
one of the verification's), `desc_sha256` of the served text, **`verifiers`** (the agents that
verified it, one per verification round, in order) and **`verified_sha256`** (the `text_sha256` the
last round recorded at its import: the sha256 of the text its verifier was shown and confirmed,
markers included - recorded evidence, not a hash recomputed at build: `run_verification` holds it to
what the check composes, `wc_problems` and the transaction's invariant 5 to `desc_sha256`). It is public (`/api/sites/{id}` serves `raw_data` whole), so it carries
each verified quote's sha256 and never its words; the words, URLs, titles, every agent answer, what
the check said of each quote, each sentence's decision before the verification (`checked`) and the
whole verification record (`verification`: status, the sentences the check kept, every round with
its agent, prompt and answer sha256, the verdicts with the quote check's outcome, `coherent`,
`broken`, what it dropped and the text it judged) are in the journal evidence of both rows
(`remediation_change_log.evidence`), from which `verify_writes4 --lane p4wc` re-composes the text
and re-derives the verification.

**The invariants** (`wc4.wc_problems`, asked by the plan, the in-database transaction, the read-back
and the acceptance): a kept text carries its check record whose `desc_sha256` and `verified_sha256`
are the text's; a provenance beside it is lane L's and hashes the text (D4); the citations are
exactly the numbers the markers use, `1..N` by first use, each `{n, url, title, domain}` with the
URL's host (D1); the check record's kept sentences cite those numbers. A cleared site carries none
of the three keys.

**The verification the plan rests on** (`wc4.verification_problems`, asked by `write4.load_wc_plan`
for every outcome - a plan fails whole -, by the plan's rules for every site's rows, by `build`, and
by the acceptance through `evidence_problems`): the record is there; it is exactly what its rounds
give from the check's decisions, every round read over the text it recorded (`text_sha256`); the
evidence's final decisions are the verified ones; a kept text
is the one the last verifier confirmed and its verification ended `verified`, a cleared site's
`cleared` or `nothing-kept`; no verifier is an agent that checked the site, and none verified it
twice. A plan built before the verify stage has no record and is never written.

**The AI disclosure is required, not only checked where present** (EU AI Act; the review of
2026-09-26). The journal evidence records the checked text's marking (`wc4.marking_record`: `L`,
`march-unmarked` or `unclaimed`, and the snapshot hash lane L's claim rests on).
`wc4.disclosure_problems` requires lane L's provenance hashing a kept March text, and none on an
unclaimed or pre-March text or a clear; `build`, the writer's plan (`_validate_wc_sites`, which
re-derives the marking from the row's own old value, `old_marking_problems`) and the acceptance
(`evidence_problems`) all ask it. A regression that dropped the provenance would otherwise pass every
invariant above.

**Rendering, no design change.** Every reader derives the disclosure from
`api/services/description_provenance.description_disclosure` (`/api/sites/{id}`, the SSR payload of
`/sites/{country}/{slug}`, the public v1 API): the checked March text keeps `ai: generated`, lane
`L`, the existing AI footnote, no licence and no attribution line; an unclaimed text still claims
nothing; a cleared site is a page without a description, notice or `meta name="description"`
(`tests/api/test_wc_disclosure.py`, `render.test.tsx`).

## 3. Where things live, and who may write them

- Run directory: `output/remediation/wc_runner/runs/<run>/` - `ROWS.jsonl`, `READ.json`,
  `POPULATION.json`, `SITES.jsonl`, `ROUNDS.jsonl`, `round-<n>/ANSWERS.jsonl` and `REASK.json`,
  **`pages/`** (the import's own page store), `verify/round-<n>/ROUND.json` (the export: handoff,
  batches, the sentences each question showed) and `VERIFIED.jsonl` (the import, per site),
  `verify/pages/` (the pages the verifiers quoted, fetched by code), `FINAL.jsonl` (with each site's
  `verification`: status, verifiers, each round's verdicts, coherence, broken sentences and drops),
  `SUMMARY.json` (the verification's counts, and the same record per site under
  `verification.sites`), `WC4.jsonl` (the gate plan: each outcome's journal evidence carries the
  whole verification record), `judge/` (the pilot's measurement, with its own `pages/`;
  `ROUND.json` and `RESULT.json` name the judged plan's sha256).
- Handoff: `output/remediation/handoff/wc-<run>-r<round>/<batch>/` (`MANIFEST.jsonl`, the prompts,
  the answers), the agent's page store `<batch>/pages/` (filled by `check-answer`), and its scratch
  `output/remediation/handoff/wc-<run>-r<round>-scratch/<batch>/`; the verification's
  `wc-<run>-verify/` and `wc-<run>-verify2/` (batches `verify-NNNN`, `verify2-NNNN`, scratch
  `<handoff>-scratch/<batch>/`). Batches are independent: one agent per batch, its own scratch and
  page store; a verifier batch is never answered by an agent that answered any other batch of the
  run (the orchestrator's rule; the import refuses a name that checked or verified the site).
- **The import never reads an agent's page store.** It fetches every quoted URL once per run into
  `<run>/pages/`, as the acceptance does (`<run>/judging/pages/`): what counts rests only on pages
  code fetched itself. A page that failed in round 1 stays failed in the re-ask.
- The apply root is the lane's: `output/remediation/logs/_write_apply_p4wc/`; step logs in
  `output/remediation/logs/p4wc/`.

## 4. The runbook

From the main checkout (after `wip/wc` and `wip/wc2` are merged), main venv. `R`, `P` and the
handoffs are the names of this run; numbering continues past every earlier WC plan
(`--first-batch`, section 5).

    PY=C:/PythonProjects/AncientMap/.venv/Scripts/python.exe
    M=output/remediation; RUNS=$M/wc_runner/runs; H=$M/handoff; L=$M/logs/p4wc
    mkdir -p "$RUNS" "$L"      # both are gitignored: a fresh checkout has neither
    C="$PY scripts/remediation/wc/cli.py"; OH="$PY scripts/remediation/opus_handoff.py"
    G="$PY $M/tools/write_gate4.py --group WC"
    # the acceptance names lane WB's provenance stamp as a later lane (section 5): WB writes
    # raw_data._card_provenance into the sites WC made final, and without it that is CHANGED LATER
    V="$PY $M/tools/verify_writes4.py --lane p4wc --allow-stamp wb-teaser-prov-%"
    # once lane WB's disclosure correction has run (CARD_DESCRIPTIONS.md 5.9) add that lane's own stamp
    # pattern - by name, never `%`, and WITHOUT quotes (V is expanded unquoted, a quote would stay in
    # the argument and match no stamp): V="$V --allow-stamp wb-card-disclosure-s%"

**0. Preconditions.** WA's last P4 step is accepted (the read must see WA's texts). The gates of
section 7 are green on the merged tree. No run built before 2026-09-27's verify stage is written:
its outcomes carry no verification, and the writer refuses them. `$M/logs/_write_apply_p4wc/` holds
no batch of a plan you do not name. Any other later writer of these sites' `raw_data` than lane WB
(a hand edit, a lane not named in `V`) makes the next acceptance report CHANGED LATER: read it,
never widen `--allow-stamp` to pass it.

**1. The pilot (20 sites), then its independent measurement.**

    P=pilot-2026-09-DD
    $C read   --run-dir $RUNS/$P                                   # one read-only SELECT
    $C export --run-dir $RUNS/$P --handoff $H/wc-$P-r1 --pilot 20 --seed <S>
    # per batch wc-0001..wc-0004, one Opus agent each (14-16 in parallel), whose whole instruction is
    $C brief  --run-dir $RUNS/$P --handoff $H/wc-$P-r1 --batch-id wc-000N
    $OH validate --dir $H/wc-$P-r1                                 # must be clean
    $C import --run-dir $RUNS/$P --handoff $H/wc-$P-r1              # fetches into $RUNS/$P/pages
    # only if the import reports to_reask > 0 (once):
    $C export-reask --run-dir $RUNS/$P --handoff $H/wc-$P-r2
    #   ... the round-2 agents (brief with --handoff $H/wc-$P-r2), validate, import ...
    # the verification: every site whose check kept a sentence, one NEW Opus agent per batch -
    # never an agent that checked (the brief names it opus-wc-verify-000N)
    $C verify-export --run-dir $RUNS/$P --handoff $H/wc-$P-verify   # stage verify, verify-000N
    $C verify-brief  --run-dir $RUNS/$P --handoff $H/wc-$P-verify --batch-id verify-000N
    $OH validate --dir $H/wc-$P-verify
    $C verify-import --run-dir $RUNS/$P --handoff $H/wc-$P-verify   # prints to_verify2
    # only if verify-import reports to_verify2 > 0 (once): the texts a drop changed, new agents
    $C verify-export --run-dir $RUNS/$P --handoff $H/wc-$P-verify2  # stage verify2, verify2-000N
    $C verify-brief  --run-dir $RUNS/$P --handoff $H/wc-$P-verify2 --batch-id verify2-000N
    $OH validate --dir $H/wc-$P-verify2
    $C verify-import --run-dir $RUNS/$P --handoff $H/wc-$P-verify2
    $C build  --run-dir $RUNS/$P --first-batch 4001                 # FINAL, SUMMARY, WC4.jsonl
    $C judge-export --run-dir $RUNS/$P --handoff $H/wc-$P-judge     # the post-verification text
    # per judge batch, one FRESH Opus agent - no checker and no verifier of this run (the brief
    # names it opus-wc-judge-<batch>):
    $C judge-brief  --run-dir $RUNS/$P --handoff $H/wc-$P-judge --batch-id judge-000N
    $OH validate --dir $H/wc-$P-judge
    $C judge-import --run-dir $RUNS/$P --handoff $H/wc-$P-judge     # RESULT.json, JUDGE_EXIT=

A verifier checks each answer's shape with `verify-check-answer` (the brief gives the command;
nothing is fetched, no verdict judged) and records it with `opus_handoff.py answer --model <the model id it runs as>`. `verify-export`
decides the round by itself: `verify` first, `verify2` only after `verify` is imported and only for
the sites a drop changed; it refuses with "nothing to verify" when no site is due (then build).
`verify-import` imports a round once and refuses a verifier whose name checked or verified the site;
it records the sha256 of the text each question showed. The check `import` imports a round once, and
none once `verify-export` ran: a check answered again is a new run (a new `--run-dir`, new handoffs).
`build` refuses while a round is due, and refuses a round whose recorded text (`text_sha256`) or
question (`prompt_sha256`) the check no longer gives. The judge measures the text **after** the verification: the
pilot passes only if the check and the verification together leave no WRONG kept sentence and no
incoherent site.

**The pilot's pass mark** (`cli.J_THRESHOLDS`, sealed with the lane, unchanged by the verification):
no kept sentence the judge shows `WRONG` with a quote code found; at most 5 % of kept sentences
`UNSUPPORTED` (a `WRONG` whose quote was not found counts here); no site whose kept text is
incoherent (a pronoun without its referent, an ungrammatical trim, a trim that changed what the
sentence says); every judged site answered by a fresh agent - since 2026-09-27 one whose name
checked or verified **no** site of the run (it was: none of the site's own check questions).
`DROP_WRONG` (a dropped sentence a source supports) is measured and reported, not gating: a wrong
drop loses text, never publishes a false one. `JUDGE_EXIT=1` stops the lane: fix the cause, re-pin,
and run a new pilot (a new run, a new seed), never a re-judge of the same answers. **The gate
enforces it** (`cli.pilot_approval`): no WC plan is planned unless the first `--wc-plan` is a pilot
run's whose `judge/RESULT.json` says `passed: true`, and every pilot run named passed **on exactly
that plan** (`plan_sha256` in `RESULT.json` is the sha256 of the `WC4.jsonl` its judge judged; a
plan built again afterwards is refused); the gate prints each approving pilot with its RESULT.json
sha256. So the pilot is judged before its own dry run.

**2. Write the pilot**, in its own step:

    $G --wc-plan $RUNS/$P/WC4.jsonl                                # dry: plan + render, read-only
    $G --wc-plan $RUNS/$P/WC4.jsonl --rehearse                     # every batch, ends in ROLLBACK
    $G --wc-plan $RUNS/$P/WC4.jsonl --apply --step 100
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-pilot.log
    $G --accept $L/accept-pilot.log

**3. The mass run, in chunks.** The import fetches every quoted page itself, one request per host
per second, so one round of ~3,000 sites would spend hours in a single import before the first
write. The mass run is therefore a series of chunk runs of a few hundred sites (`--limit`), each
read, exported, answered, imported, built and written on its own; a chunk's `--after` names every
earlier chunk whose plan is **not yet written** (a written site leaves the population by itself as
`checked-before` or, cleared, `no-description`). The pilot, written in step 2, needs no `--after`.

A site a written batch refused (`moved-since-check`: its text moved between the check and the
write) is asked again by the next chunk, read afresh. Every later gate run names every plan, the
earlier one included, and the later plan **takes the site over**: the earlier batch refuses it as
`asked-again-later` (its written rows stay what they were: none for that site), the later batch
plans it (`write4.plan_wc`). The same holds for a site `revert4 --site` took back from a written
batch and a later chunk asks again: the earlier batch's re-plan leaves it out on the reversal proof
(`sites_taken_back`). A site a written batch **wrote** and a later write superseded (lane WN's text
over a WC clear, a later list run, a Phase-4 re-target; 2026-10-24) is still that batch's: its re-plan
reads what the batch wrote (`write_gate4.wc_bases`, from the batch's own `PLAN.jsonl`) and plans the rows
it was written from, whatever production holds now; what came after is the acceptance's question. Should
two batches still both plan rows for one site - two chunks read before
either was written, the `--after` left out - the gate stops before rendering anything and names the
site; rebuild the later chunk as a new run exported with `--exclude` for it (a run has one
population), and move the old chunk's rendered, never written batch directories out of the apply
root (the gate refuses batches of a plan not named).

    R=mass-01
    $C read   --run-dir $RUNS/$R
    $C export --run-dir $RUNS/$R --handoff $H/wc-$R-r1 --limit 500 [--after $RUNS/<unwritten chunk> ...]
    #   ... one Opus agent per batch (brief), 14-16 in parallel; validate; import;
    #   export-reask / agents / validate / import once if to_reask > 0 ...
    $C verify-export --run-dir $RUNS/$R --handoff $H/wc-$R-verify
    #   ... one NEW Opus agent per verify batch (verify-brief), validate, verify-import;
    #   verify-export --handoff $H/wc-$R-verify2 / new agents / validate / verify-import once if
    #   to_verify2 > 0 ...
    $C build  --run-dir $RUNS/$R --first-batch <the last ordinal of every earlier WC plan + 1>

Repeat with `mass-02`, `mass-03`, ... until `export` refuses with "nothing to ask". A chunk has
no judge of its own: the verification is what stands between its check and its write, and the
writer refuses a plan whose sites lack a passed verification (`write4.load_wc_plan`).

**Costs of the verification** (estimates from the pilots of 2026-09-27; measure them on the next
pilot). The population read on 2026-09-27 00:43 UTC holds 2,168 sites (8,342 sentences; WA was still
writing, so a later read holds fewer). In both pilots 18 of 20 sites kept a sentence, so `verify`
asks about 90 % of a chunk's sites - one question per site, 5 per batch: for the whole population
about 1,950 questions in about 390 batches, next to the check round's 2,168 questions in 434. A
verify question carries the kept text only (the pilots: about 3 kept sentences a site, their quotes)
and the verifier researches every kept sentence on the web, so it costs about what a pilot judge
question does - of the order of the ~11k tokens per site measured for Phase 4's Opus sentence audit
(2026-09-24/25). `verify2` asks only the texts a drop changed: the judges'
findings of the two pilots would have sent 1 and 3 of 20 sites (5-15 %, about 100-300 questions for
the population), each a text shorter by the dropped sentence. The verification therefore adds
roughly as much agent time as the check round itself, and no fetch time worth counting: the
verifiers' quotes are fetched once per run and only recorded.

**4. Write each chunk, one step of at most 100 sites per invocation** (5 write batches of 20), each
accepted with 0 deviations before the next; every WC plan whose batches are in the apply root is
named, in run order, the passed pilot's first (the gate refuses an apply root holding batches of a
plan not named, and plans nothing unless a passed pilot heads the list):

    PLANS="--wc-plan $RUNS/$P/WC4.jsonl --wc-plan $RUNS/mass-01/WC4.jsonl"   # ... and every later chunk
    $G $PLANS                                                                 # dry
    $G $PLANS --rehearse
    # per step, until the gate says there is no open batch left:
    $G $PLANS --apply --step 100
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-step-NN.log
    $G --accept $L/accept-step-NN.log
    # at the end: every planned row written
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl --complete

**5. Afterwards** (workstream WF): the static export (`public/data/` carries the descriptions), the
Qdrant resync, IndexNow for the changed site pages; then WB writes each site's card from its final
description.

## 5. What each gate checks

| gate | checks | refuses |
| --- | --- | --- |
| `export` | a fresh population, the frozen question per site; `--pilot` a seeded draw, `--limit` a chunk | a run exported twice; `--pilot` without `--seed`; `--limit` below 1 or beside `--pilot`; an empty population ("nothing to ask"); a handoff that is not empty |
| `check-answer` (the agent's aid) | shape, fetch into the batch's store, quotes, mirror and title rules, the text the answer leaves | nothing is recorded; exit 1 while not clean |
| `opus_handoff.py validate` | every question answered once, no stale or orphan answer | the import runs only on a clean round |
| `import` | the manifest is the round's record; every prompt rebuilt byte for byte; the answer's shape; every quote on the run's own fetch | a changed question (`not this question's`); an unvalidated round; a round imported twice; any check round once a verification round is exported |
| `export-reask` | the sentences round 1 could not count, with what failed | a second re-ask round |
| `verify-export` | every check round imported; `verify`: every site whose check kept a sentence, its kept text as published; `verify2`: after `verify` is imported, every text a drop changed that keeps a sentence | a round exported but not imported; a third round; a handoff that is already a round or not empty; nothing due ("nothing to verify") |
| `verify-check-answer` (the verifier's aid) | the answer's shape (`answers.parse_verify`) | nothing is recorded; exit 1 while not in shape |
| `verify-import` | the round validates; every prompt rebuilt from the site's state at this round, byte for byte; the answer's shape; every quote checked on the run's own fetch (recorded, not gating: a WRONG drops either way); the sha256 of the text each question showed recorded (`text_sha256`); every site's round read by `wc4.run_verification` before anything is written | a verifier whose name checked the site or verified it in round 1; a site whose check moved since the export (no longer due, another kept set, another question); a manifest that is not the round's record; a handoff that is no verification round; a malformed answer; an unvalidated round; a round imported twice |
| `wc4.trim` (import, `check-answer`, build) | the piece: once, between words, no bare modifier or hedge frame, no qualifier taken off what stays (a telling or doubt of the sentence, a report outside its own figure, a negation's clause), no end of an unpunctuated sentence; the rest: no new sentence problem, the opening and the end asked apart | the answer is not in shape: the sentence is re-asked once, then dropped |
| `build` | every site's decisions, pronoun rule, verification, text, citations, record (verifiers, verified text), raw_data, evidence with the marking and the verification record; `wc_problems` and `evidence_problems` (the AI disclosure the marking requires, the verification) on each | a due or unimported re-ask; a verification round due or exported and not imported; a verification round whose recorded text (`text_sha256`) or question (`prompt_sha256`) the check no longer gives; `--first-batch` below 4001; a site never answered |
| `judge-import` | the judge round validates; quotes on the judge's own fetch; independence from every checker and verifier of the run; `RESULT.json` names the judged plan's sha256 | `JUDGE_EXIT=1` below the pass mark |
| gate: the pilot's verdict (`cli.pilot_approval`) | the first `--wc-plan` is a pilot run's, and every pilot named has `judge/RESULT.json` `passed: true` on exactly this plan (`plan_sha256`) | the whole run: nothing is planned |
| gate: the verification (`write4.load_wc_plan`, `wc4.verification_problems`) | every outcome of every named plan carries a verification record that holds (section 2) | the whole run: a plan built before the verify stage, a verifier that checked the site, a record that is not what its rounds give, a round read over another text than it recorded |
| gate dry run | reads each site's live description and raw_data (read-only); plans: a site the batch wrote is the batch's - re-planned from what it wrote (`wc_bases`), whatever came after; an unwritten site needs the checked description and the description's own state in raw_data (`write4.description_part`: WC's keys, the provenance's Phase-5 card left out unless the write keeps one) - a key of another lane that moved since (WB's `_card_provenance`, a field lane's marker) is kept and the row is planned over the live raw_data, which the transaction holds whole (the count is printed: "planned over a live raw_data another lane moved") | `written-by-p4` (a P4 text since), `asked-again-later` (a later plan asks it again and this batch did not write it), `moved-since-check` (not written by the batch and the description or its own raw_data state moved) - per site, the rest of the batch goes on |
| gate: closed batches (`closed_wc_batches.verify`, 15.10) | a batch of the apply root no named plan plans is accepted only when a versioned record closes it and still holds (the recorded batch bytes, the journal's rows, the recorded acceptance, nothing stopped); a closed batch is never planned again | the whole run: a batch neither named nor closed, a record that does not hold, a closed batch a named plan plans |
| gate: one site, one batch (`write4.wc_sites_planned_twice`) | no site is planned with rows by two batches | the whole run, before anything is rendered |
| gate plan (`validate_rows`) | site-atomic pairs (kept, clear, raw_data alone for a byte-identical text, the description alone for the clear of a NULL raw_data), one evidence on both rows, the evidence's transition, `wc_problems`, the recorded marking re-derived from the row's old value and the AI disclosure it requires, the verification (`verification_problems`), no key outside the three changes, no full provenance | the whole batch |
| in the transaction | guards 1-4 (curated site, allow-list, real change - NULL only for WC's two clear tests, old value held), invariants 1-2 (new values, journal both ways), 5 (the check record's `desc_sha256` and `verified_sha256` are the description's), 6 (provenance is lane L's and hashes it; a cleared description leaves none of the WC keys) | `RAISE`: nothing is written |
| read-back and inverse proof | every row, the journal, `wc_problems` on the stored pair; `ROLLBACK.sql` rehearsed | `STOPPED.json` |
| `verify_writes4 --lane p4wc --allow-stamp wb-teaser-prov-%` | the chain (a later write by lane WB counted as superseded, any other as CHANGED LATER), `wc_problems` and T08 on every written site, and that the live description, citations, check record and AI disclosure are exactly what the journal evidence of its last WC write composes, after the verification that evidence records (read from either row of the write) | any deviation: the step is not accepted |
| `--accept` | the log is one run of the acceptance, lane p4wc, `RESULT: 0 deviation(s)` | the next `--apply` until accepted |

## 6. How to undo

The journal is the undo (`revert4.py` reads what to reverse from `remediation_change_log`; no
local file needed). Its conditional `WHERE` needs each field to still hold the value WC wrote: a
later write to the site's description or raw_data (WB's, WD's, a hand edit) makes it refuse, and
nothing is reversed - revert that later write first.

    R4="$PY scripts/remediation/phase4/revert4.py"
    $R4 --stamp-like 'phase4wc:p4wc-4003:%' --rehearse          # one write batch, ends in ROLLBACK
    $R4 --stamp-like 'phase4wc:p4wc-4003:%' --apply
    $R4 --stamp-like 'phase4wc:%' --site <site id> --apply       # one site of a written batch
    $R4 --stamp-like 'phase4wc:%' --apply                        # the whole lane
    $G --close-reverted                                          # a step reverted before its acceptance

A reverted batch is written again only as its next round (`--apply --round 2`, on production's
proof that round 1 is reversed). A reversal restores the checked March text, its old citations and
its lane-L provenance byte for byte, a cleared site's too (`test_revert4_takes_a_written_wc_chunk_
back_the_cleared_site_included`).

## 7. Gates of the code (2026-09-26, worktree `wip/wc`)

    ./.venv/Scripts/python.exe -m pytest -q -rs --timeout 90 -m "not integration and not live_llm"
    ruff check api/ pipeline/ ; ruff format --check <touched files> ; lint-imports
    vulture api/ pipeline/ .vulture_whitelist.py --min-confidence 80
    cd ancient-nerds-map && npm run type-check && npm run test
    $PY scripts/remediation/phase3/mutation_sweep.py "wc "

Measured 2026-09-26 in the worktree (main venv): pytest **7,246 passed**, 118 skipped, 57
deselected (115 skips are gitignored data absent from a worktree - Natural Earth caches, the
snapshot, the phase-3 worklist, bcases, fonts, video assets, the design file, exports; 3 are
older and unrelated: two retired article-generator tests and the opt-in `THEO_REGEN_TEST`); ruff
check and format clean; lint-imports 2 contracts kept; vulture clean; type-check clean; vitest
1,007 tests in 105 files. Mutation sweep: the 58 WC cases **and** the 317 older cases on the files
this lane changed (`write4.py`, `write_gate4.py`, `verify_writes4.py`, `quotes.py`,
`write_stage.py`): **375/375 caught**, the tree byte-identical afterwards.

**After the review's fix round** (2026-09-26, worktree, main venv): pytest **7,316 passed**, 115
skipped, 57 deselected (112 skips are gitignored data absent from a worktree, 3 the older opt-in or
retired tests above); ruff check `api/ pipeline/` clean, ruff check and format clean on the 17 touched
Python files; lint-imports 2 contracts kept; vulture clean; the Lyra import check green (the fix
round touched `pipeline/lyra/text_sentences.py`); no frontend file changed. Mutation sweep: the 86
WC cases in one run **86/86 caught**, and the 340 older cases on every file the fix round changed
(`write4.py`, `write_gate4.py`, `sentences.py`, `verify_writes4.py`, `acceptance/judge.py`,
`text_sentences.py`, the sweep itself) **340/340 caught**, the tree byte-identical after each run.

**After the verification** (2026-09-27, worktree `wip/wc2`, main venv): pytest **8,351 passed**,
119 skipped, 57 deselected (116 skips are gitignored data absent from a worktree, 3 the older opt-in
or retired tests above); ruff check `api/ pipeline/` clean, ruff check and format clean on the 12
touched Python files; lint-imports 2 contracts kept; vulture clean; nothing under `pipeline/` or the
frontend changed (no Lyra import check, no vitest run needed). Mutation sweep: the 31 verification
cases (`"wc verify"`) **31/31 caught**, and the whole WC set (`"wc "`, the 86 earlier cases with the
re-anchored judge case and the 31 new ones) **117/117 caught**, the tree byte-identical after each
run. (Re-measured the same day after `SUMMARY.json` gained each site's verification record,
`verification.sites`, and its mutation case: the counts above.) The verification's tests:
`tests/remediation/test_wc_verify.py` (55), plus the gate's refusal, the pilot plan's tie, the
acceptance's re-check and invariant 5 in `test_phase4_wc_write.py`.

**After the review of 2026-09-27 and its fix round** (section 10; worktree `wip/wc2`, main venv):
pytest **8,363 passed**, 119 skipped, 57 deselected (the same skips as above); ruff check `api/
pipeline/` clean, ruff check and format clean on the 8 touched Python files; lint-imports 2
contracts kept; vulture clean; nothing under `pipeline/` or the frontend changed. Mutation sweep:
the whole WC set (`"wc "`, 130 cases with the 13 new ones) **130/130 caught**, the tree
byte-identical afterwards. `test_wc_verify.py` now holds 67 tests.

End-to-end smoke on live data (Duggleby Howe, one site; a machinery test, never written): export,
brief, `check-answer` against the live Wikipedia page (the circa-date trim applied, the rejoined
"Rev." sentence intact, a tab-title `Duggleby Howe - Wikipedia` refused as `title not on page`),
record, validate, import (its own fetch into the run), build, and the gate's dry run against
production's live row (read-only): 2 rows planned, no refusal. An import after the question text
changed was refused (`the exported prompt is not this question's`), as designed.

## 8. Known limits and merge notes

- The fetcher follows redirects without re-checking the target host (the same as the Opus
  re-verification's `quotes.http_client`); `not_fetchable` refuses production and non-public URLs
  before the first request.
- **Independence of the verifiers and the pilot's judge is procedural.** `verify-import` compares a
  verifier's `answered_by` with the site's check answers and its round-1 verifier, `judge-import` the
  judge's with every check and verification answer of the run; all are the names the briefs
  prescribe (`opus-check-r<round>-<batch>`, `opus-wc-verify-<n>`, `opus-wc-verify2-<n>`,
  `opus-wc-judge-<batch>`), so the comparison catches a mislabelled or reused agent, not a checker
  that verifies or judges under another batch's name. The orchestrator spawns every verifier and
  judge batch as a new agent that answered no other batch of the lane. The Opus handoff records no
  other identity: `CLAUDE_CODE_SESSION_ID` is visible in an agent's shell, but it is unverified
  whether batch agents of one workflow get distinct ids, and a shared id would mark every judge
  dependent and block every pilot. Independence therefore rests on spawning the judges as their own
  agents with a brief that forbids reading any other batch (the review of 2026-09-26, not changed).
- **A trim's meaning beyond the qualifier rules** (a cut that keeps a grammatical sentence but
  narrows or shifts it otherwise) is the agent's (rule 5), the verifier's (`coherent`, `broken`) and
  the pilot judge's (`coherent`); code refuses the forms it can read (section 2).
- **The tie of a verification to its text rests on the run's files** (section 2, "The data ties
  every verification to the text it showed"). `verify-import` writes `text_sha256` and
  `prompt_sha256` into `verify/round-<n>/VERIFIED.jsonl`, and no command rewrites a recorded round
  or a check round a verifier was shown; a hand edit that changed a check's `ANSWERS.jsonl` and both
  recorded hashes consistently would pass, as a forged journal would. The run directory is the
  lane's own.
- **The verification only drops.** A sentence a verifier wrongly finds UNSUPPORTED is lost (the
  pilot judge measures such losses among the dropped sentences as `DROP_WRONG`, reported and not
  gating); nothing a verifier says is ever added to a text.
- `mass4` digests `scripts/remediation/phase4/*.py`: this lane adds `wc4.py` and changes
  `write4.py` and `sentences.py` (the group pattern `protected_pattern(*groups)`, `PROTECTED`
  unchanged), so it is merged into a tree only when no mass4 run executes from that tree. The
  verification of 2026-09-27 (`wip/wc2`) changes `wc4.py` and `write4.py` again: the same holds.
- Outside the lane's own files the fix round of 2026-09-26 touched `pipeline/lyra/text_sentences.py`
  (the two halves of `is_complete_sentence`, behaviour unchanged, Lyra import check green),
  `scripts/remediation/acceptance/judge.py` (its clock and writers now `run_files.py`'s) and the
  new `scripts/remediation/run_files.py`.
- WA changes `write4.py`, `write_gate4.py`, `verify_writes4.py` and appends to
  `mutation_sweep.py` too; the hunks are adjacent (the rule constants after `RULE_MARKED`, the plan
  loaders, the gate's `_run`, the end of the sweep), so the conflicts are mechanical. Re-run the
  sweep's `"wc "` cases after the merge.
- Lane WB (`wip/wb`) spells WC's check key as a literal until the merge (its CARD_DESCRIPTIONS.md,
  section 7); WB's step runbook needs nothing from WC's, but WC's acceptance names WB's provenance
  stamp (`--allow-stamp wb-teaser-prov-%`, section 4).

## 9. The independent review of 2026-09-26 and its fix round

The review (HEAD `5ff0a31`, verdict "fix") reported 3 major and 9 minor findings. Each, with what
became of it:

| # | finding | outcome |
| --- | --- | --- |
| 1 | a trim may cut inside a word or number (`5` of `3500`, ` c. 3000 BC` of `c. 3000 BCE`) | fixed: `cuts_token` (hyphen, apostrophe and separators join a token) |
| 2 | a hedge or reporting frame with filler words passes (`According to legend, `, `It is believed that `) | fixed: frame words in `bare_modifier`; `qualifier_problem` refuses a telling or doubt of the sentence anywhere and a report outside its own figure |
| 3 | lane WB's `raw_data` stamp makes a written site "moved": the re-plan stops in `sites_taken_back`, the acceptance reports CHANGED LATER | fixed: a written site is the batch's while its description and WC's three keys are the outcome's; the acceptance names `--allow-stamp wb-teaser-prov-%` (section 4) |
| 4 | a site a written plan refused and a later chunk asks again: "listed twice", the run refused | fixed: outcomes by plan batch; the later plan takes the site over (`asked-again-later`); two batches that still both plan a site stop the gate before rendering |
| 5 | completeness compared as one problem: a stored `Židovar ...` lets any fragment pass | fixed: the opening and the end asked apart (`text_sentences.opens_like_a_sentence` / `ends_like_a_sentence`); no piece takes the end of a sentence stored without its final mark |
| 6 | a cut inside a negated clause widens or inverts it | fixed for the forms code can read (a negation cut without its clause, a piece inside a negation's clause); meaning otherwise stays the agent's and the pilot judge's (section 8) |
| 7 | the AI disclosure was checked only where present | fixed: the evidence records the marking; `disclosure_problems` requires lane L's provenance on a kept March text in build, plan and acceptance |
| 8 | independence compares self-reported names; nothing ties a mass plan to a passed pilot | gating fixed (`cli.pilot_approval` in the gate); identity not changed - no verifiable per-agent identity exists in the handoff (section 8) |
| 9 | the 14 unclaimed texts go beyond O5 | no change: the owner's O9 decision on D7 assigns them to WC with no AI claim (section 1) |
| 10 | the runbook's `$L` does not exist | fixed: `mkdir -p "$RUNS" "$L"` |
| 11 | duplicated file helpers; a weak UUID check | fixed: `scripts/remediation/run_files.py` shared with `acceptance/judge.py`; `revert4.check_site` |
| 12 | the worktree held an uncommitted, unpinned half-fix | fixed: finished, pinned, committed |

Found while testing finding 4: the clear of a site whose `raw_data` is NULL planned a NULL-over-NULL
row that the plan's rules refuse, which would have stopped the whole batch (12 of the 14 unclaimed
texts); such a clear is now its description row alone, and the acceptance reads a site's evidence
from either row.

## 10. The verification of 2026-09-27 (worktree `wip/wc2`)

Both pilots of 2026-09-27 failed the sealed judge gate on single items, neither was written:

| pilot | sites | kept | dropped | judge |
| --- | --- | --- | --- | --- |
| `pilot-2026-09-27` | 20 | 59 (39 whole, 20 trimmed) | 17 | 1 WRONG (Cloghanmore: "passage tomb-style" and "the only court tomb with carvings", disputed), 0 unsupported, 0 incoherent |
| `pilot-2026-09-27b` (rule 1 re-pinned, eae4f88) | 20 | 51 | 22 | 1 WRONG ("carved" where the sources say built), 1 incoherent (Nyons: a trim of sentence 1 left sentence 2's "the ancient name" pointing at another referent), 1.96 % unsupported |

A single checking pass lets about one error in 50-60 kept sentences through; the gate allows none.
The same problem in lane WB (every card faithful to its description, 3 of 40 repeating a sentence the
web contradicts) was solved by a web verification of every accepted card (`CARD_DESCRIPTIONS.md`
2.1). Lane WC now does the same per site (section 2, "The verification"): an independent verifier
on the kept text as published, drops only, a second verifier for a text a drop changed, the site
cleared when that one does not confirm it; the record in the journal, the verifiers and the verified
text's sha256 in the check record, the writer refusing a plan without it, and the pilot's fresh judge
measuring the text after the verification against the unchanged thresholds. The next pilot is a new
run with a new seed, built and judged with this stage.

**The independent review of 2026-09-27 and its fix round.** The review of `wip/wc2` (HEAD
`39ad5fd`, verdict "fix") reported 1 major and 2 minor findings, reproduced in a copy of that HEAD:

| # | finding | outcome |
| --- | --- | --- |
| 1 (major) | a round was tied to its site only by sentence numbers: `text_sha256` was recomputed at build from whatever the check composed then, `prompt_sha256` was never asked again, and the check `import` could be re-run over `round-<n>/ANSWERS.jsonl` - a text no verifier saw could be built with a record saying `verified`, and `verified_sha256` always equalled `desc_sha256` | fixed: `verify-import` records `text_sha256` (a round key); `run_verification` reads a round only over that text, so `build`, the plan loader, the plan's rules and the acceptance refuse a moved check; `build` asks every round's question again against `prompt_sha256`; the check `import` is write-once and refused once a verification round is exported (lane WB's `run.import_stage`); `verified_sha256` is the recorded hash (section 2) |
| 2 | one frozen question serves `verify` and `verify2`, and told every verifier that the sentences named in `broken` "are removed and the rest is verified again" - untrue at `verify2`, which clears the site | fixed: "they are removed; what remains is published only if a verifier confirms it, else the whole description is cleared"; `VERIFY_QUESTION` re-pinned |
| 3 | refusals of `verify-export` and `verify-import` without a test or mutation case: a reused, non-empty or unknown handoff, a check that moved between the export and the import, a manifest that is not the round's record | fixed: a test for each (`test_wc_verify.py`), and mutation cases that disable each guard |

Thirteen mutation cases were added to `WC_VERIFY_MUTATIONS` (section 7).

## 11. Site-list runs (`wc-list`, owner decisions of 2026-10-01; worktree `wip/wn`)

Owner decisions (verbatim answers of 2026-10-01): (1) evidence for a researched field value:
"Wikipedia/Wikidata reicht" - one source suffices, one verbatim quote the machine finds on the page
it fetched itself, no second agent for the evidence; other reputable pages where Wikipedia and Wikidata
say nothing. (2) A field the research cannot source: "Feld bleibt leer". (5) The orchestrator is Opus
5.5, every answering agent Sonnet 5.5: the briefs below tell the agent to record with `--model
claude-sonnet-5-5`, and every new write discloses `model4.AI_SYSTEM`. Lane WC already worked this way
(one quote per kept sentence, found by code on its own fetch; a sentence no source supports is
dropped, the field stays as the sources leave it); what this section adds is the **site list**.

A site-list run is a WC run over exactly the curated sites a file names - **whatever their text is** -
and so the same check, verification, build and write reach the sites WB's web verifiers found
contradicting a sentence of their description (`DESCRIPTION_DEFECTS.jsonl`, CARD_DESCRIPTIONS.md 2.2;
"lane WC's method"). The plain run's population and every guard are untouched (section 1, 5); a run
exported before 2026-10-01 records no `kind` and is a plain run, with every prompt and brief of it
byte for byte what it was (`tests/remediation/test_wc.py`'s pins; the new texts are
`wc/prompts_sonnet.py`, pinned in `tests/remediation/test_wn.py`).

### 11.1 What a list run asks, and how each text is written

`export --sites FILE` (one site id per line; every id must be a curated row of the read) records
`kind: wc-list` and the list's sha256 in `POPULATION.json`. A listed site is asked unless it is
`retired`, `no-description`, `provenance-unreadable`, `provenance-hash-differs`, `provenance-misaligned`
(below), `not-splittable`, `excluded` or `earlier-run`; the plain run's `phase4-text` and `checked-before`
are **asked** here. Each text is asked under its marking (`wc4.Marking`):

| marking | the stored text | the question says | the written text |
| --- | --- | --- | --- |
| `L`, `march-unmarked`, `unclaimed` | a March text (section 1) | its origin as it is (March chain, or "not recorded") | as in a plain run: kept, trimmed, dropped; lane L's provenance or none |
| `phase4` | a Phase-4 text, lane W/S/T/R's full provenance | "assembled from a Wikipedia article ... a later web check found a claim contradicted"; **no trims** | kept or dropped by sentence only (`KEEP_TRIMMED` is refused by the parser, `answers.parse_sentence(trims=False)`); the provenance it keeps is the old one **filtered to the kept sentences** (`wc4.filtered_provenance`) |
| `web` | a text lane WN wrote (lane N) | "written by an AI agent from web pages" | lane N's provenance over the new text |

- **A Phase-4 text keeps its attribution.** W and S texts are verbatim Wikipedia sentences under CC BY-SA
  4.0: dropping sentences must not drop the attribution line or the AI mark, and a trim could not be
  written into the provenance's source spans (`PublishedSentence.drop`). So the new provenance is the old
  one with `sentences` reduced to the kept ones (one published sentence per checked sentence, matched by
  index - measured 2,780 of 2,781 on 2026-10-01; the one that differs, `ef1ee8c0`, is listed
  `provenance-misaligned`, never asked), `sources` reduced to those still cited, `ai_system` the new
  write's (`model4.AI_SYSTEM`), `desc_sha256` the new text's and `card` null (its items name sentences that
  changed; lane WB writes the new card). A text no kept sentence of which cites the attribution's source
  is refused (`WcError`), as is a trimmed one. The writer holds the provenance to exactly that
  (`write4._phase4_problems`), the acceptance to one published sentence per kept sentence and no card
  (`wc4._phase4_provenance_problems`).
- **A Phase-4 text whose check keeps every sentence is not written** (`SUMMARY.json` `not_planned`,
  `FINAL.jsonl` `planned: false`): a rewrite would only swap the pinned citations for the check's. It is
  `unchanged` for a list without defect claims; for a site a WB report named (below) it is
  **`defect-kept`**: the reported claim was not resolved by a drop, nothing is written, and the site and its
  claim are in `SUMMARY.json` `defects_kept` - **the owner's list**, never read as "the defect did not
  reproduce". A text with nothing left is cleared as in a plain run (description NULL, provenance and
  citations gone).
- **What the agent is told about a defect** (`export --sites F --defects F.report.json`, the report
  `defect-sites` writes next to the list). A Phase-4 sentence is a verbatim Wikipedia sentence and
  Wikipedia is an accepted single source, so an agent that never hears the reported claim finds the
  sentence's own article, KEEPs it, and the contradicted claim stays published. The question therefore
  carries, per site, each reported claim - the sentence (`S<n>`, or "No single sentence" for the 10 lines
  WB could not tie to one), the claim, the contradicting page and its quote and whether code found the quote
  on that page (`prompts_sonnet.DEFECTS_HEAD/DEFECT_LINE/DEFECTS_TAIL`) - and says: settle it yourself;
  keep the sentence only if reputable sources support every claim **and** the page does not contradict it;
  where reputable sources disagree it is not supported, DROP it as contradicted; a KEEP of a named sentence
  says in the note why the page does not contradict it. The export refuses a report made for another list
  or another read (`defect-sites` is run on the same run's read) and a claim whose sentence number does not
  point at its own sentence text (measured 2026-10-01: 160 of 160 mapped lines match, 10 are unmapped).
  Verifier and judge questions are WC's own and unchanged: a kept defect sentence is verified on the web
  like every kept sentence.
- A text a WC check kept before (`CHECK_KEY` in `raw_data`) is asked again; its check record is replaced
  and its provenance follows its marking (lane L's moves to the new text).
- The briefs are `prompts.CHECK_BRIEF`, `VERIFY_BRIEF`, `JUDGE_BRIEF` for every kind of run, which print the
  model and role of the registry (section 15.1; before 2026-10-09 a list run had Sonnet copies of them,
  `CHECK_BRIEF_SONNET` and the like); the verifier's and the judge's questions are WC's own.

### 11.2 Measured (read-only, 2026-10-01 10:24 UTC; the fresh read's sha256 `bfcbb8ab...b8831`)

| | |
| --- | --- |
| DESCRIPTION_DEFECTS lines, 5 WB runs (`wb-pilot-2026-09-26c`, `wb-ws-2026-09-27-01/03/04/06`) | 158 (140 proven: the quote found by the machine; 18 not) |
| sites named | **126**, every line `owner_lane` WA (basis W in 156 lines, S in 2) - no WC-basis line yet |
| of them still holding the defective text (`desc_sha256` = the live description's) | 126 (none changed since: `skipped: {}`) |
| a list run over them | 126 asked, all `phase4`, none misaligned, **741 sentences** (an export of 26 batches of 5) |
| `--proven-only` | 114 sites |
| the plain run's population on the same read | 2,104 asked, 2,781 `phase4-text`, 99 `retired`, 19 `checked-before` (the written pilot), 1 `no-description` |

WB's runs `-02` and `-05` have no `DESCRIPTION_DEFECTS.jsonl` yet: rebuild the list when they have
(`defect-sites` takes every file, and a site named twice counts once).

### 11.3 The runbook

From the main checkout once `wip/wn` is merged, main venv; the variables of section 4 plus the run's:

    PY=C:/PythonProjects/AncientMap/.venv/Scripts/python.exe
    M=output/remediation; RUNS=$M/wc_runner/runs; H=$M/handoff; L=$M/logs/p4wc
    mkdir -p "$RUNS" "$L"
    C="$PY scripts/remediation/wc/cli.py"; OH="$PY scripts/remediation/opus_handoff.py"
    G="$PY $M/tools/write_gate4.py --group WC"
    V="$PY $M/tools/verify_writes4.py --lane p4wc --allow-stamp wb-teaser-prov-%"

**0. Preconditions.** The passed WC pilot's plan is written and accepted (the gate names it first, below).
No WB step is half-written for these sites. The deploy of this branch is live **before a text is
written** only for lane N (section 12.7); a list run over Phase-4 texts needs no API change.

**1. Read, build the list, export** (one fresh read per run; a run directory is written once):

    R=defects-2026-10-DD
    $C read --run-dir $RUNS/$R                                      # the one read-only SELECT
    DEF=$(for f in $M/teaser/runs/*/DESCRIPTION_DEFECTS.jsonl; do printf -- '--defects %s ' "$f"; done)
    $C defect-sites --run-dir $RUNS/$R $DEF --out $RUNS/$R/DEFECT_SITES.txt   # [--proven-only]
    #   prints the counts; DEFECT_SITES.txt.report.json carries each site's claims, `skipped` the lines
    #   not used (text-changed-since: WA or WC rewrote the text after WB's run; retired; unproven)
    $C export --run-dir $RUNS/$R --handoff $H/wc-$R-r1 --sites $RUNS/$R/DEFECT_SITES.txt \
        --defects $RUNS/$R/DEFECT_SITES.txt.report.json \
        [--pilot 20 --seed <S> | --limit N] [--after $RUNS/<an unwritten WC or list run> ...]
    #   --defects puts each site's reported claims into its question (11.1); always give it for a
    #   defect list. A list built by hand (a file of ids) has no claims and no --defects.

A list that asks nothing is refused ("nothing to ask"). `--after` works as in section 3: a site of an
earlier run not yet written is left out (`earlier-run`).

**2. Answer, verify, build** - section 4's commands with the run's names, one **Sonnet** agent per batch
(`$C brief ...` prints its instruction; 14-16 in parallel; never one agent for two batches):

    $C brief  --run-dir $RUNS/$R --handoff $H/wc-$R-r1 --batch-id wc-000N
    $OH validate --dir $H/wc-$R-r1
    $C import --run-dir $RUNS/$R --handoff $H/wc-$R-r1
    #   to_reask > 0: $C export-reask --run-dir $RUNS/$R --handoff $H/wc-$R-r2 ... validate, import (once)
    $C verify-export --run-dir $RUNS/$R --handoff $H/wc-$R-verify      # new agents: verify-brief, validate
    $C verify-import --run-dir $RUNS/$R --handoff $H/wc-$R-verify
    #   to_verify2 > 0: verify-export --handoff $H/wc-$R-verify2 ... verify-import (once)
    LAST=$($PY -c "import glob,json;print(max(int(json.load(open(f))['plan']['last'][3:]) for f in glob.glob('$RUNS/*/SUMMARY.json') if json.load(open(f))['plan']['last']))")
    $C build --run-dir $RUNS/$R --first-batch $((LAST + 1))             # FINAL, SUMMARY, WC4.jsonl

`SUMMARY.json` `not_planned.unchanged` lists the Phase-4 sites the check kept whole (nothing to write);
`not_planned.defect-kept` and `defects_kept` are the owner's list of reported claims the check left
standing (11.1) - hand it to the owner (HUMAN_ONLY), do not close it as "did not reproduce".
A run built with `--pilot` is judged (section 4, step 1: `judge-export`, `judge-brief`, one fresh Sonnet
agent per judge batch, `judge-import`) before it is written; a list **chunk** needs no judge of its own
- the verification is what stands between its check and its write - but it is approved only behind
the WC pilot (below).

**3. Write**, in steps of at most 100 sites, each accepted with 0 deviations (section 4, step 4): every
named plan in run order, the passed WC pilot first, then every earlier chunk and list run whose batches
are in the apply root, this run last:

    PLANS="--wc-plan $RUNS/<wc pilot>/WC4.jsonl --wc-plan $RUNS/<mass chunk>/WC4.jsonl --wc-plan $RUNS/$R/WC4.jsonl"
    $G $PLANS                                                       # dry: plan + render, read-only
    $G $PLANS --rehearse
    $G $PLANS --apply --step 100
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-step-NN.log
    $G --accept $L/accept-step-NN.log
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl --complete   # at the end

The writer's guards hold for a list run exactly as for a plain one (`tests/remediation/
test_wc_list.py`): a site whose description or the description's own state in `raw_data` is no
longer the checked one is `moved-since-check` (another lane's key is not: the site is planned over the live
raw_data, 15.10); a site a later plan asks again is that plan's (`asked-again-later`) and two batches
that both plan a site stop the gate before anything is rendered; `--after` leaves the earlier runs'
sites out; **a cell two plans of the lane write is a chain, not a double claim** (a text an earlier plan
wrote - a clear, a kept text - and a later list run or lane WN writes again: per site and column the rows
of the plans chain, each old value the new value of the row before; `write4.wc_sites_planned_twice` lets a
chain through and stops identical or diverging claims, the earlier batch re-plans the rows it was written
from, and the acceptance chains the planned rows and the journal rows of the cell - `tests/remediation/
test_wn_write.py`); a Phase-4 text is **not** refused as `written-by-p4` when it was asked as one (its marking
is recorded in the evidence); a plain-run outcome over a live Phase-4 text still is. The transaction's
invariant 6 holds the provenance to the lane the marking calls for (`phase4`: the old lane).

**4. Undo.** The journal (section 6): `revert4.py --stamp-like 'phase4wc:p4wc-NNNN:%' --rehearse`, then
`--apply`; `--site <id>` for one site. A reversal restores a Phase-4 text, its citations, its
provenance with the card key and `raw_data` byte for byte.

**5. Afterwards.** A repaired description changes its sha256, so the site's card turns stale and the
next WB `select` asks it again (CARD_DESCRIPTIONS.md 2.2, 3.1); then WF.

**The pilot class.** `cli.pilot_approval` approves per kind of text: a `wc` or `wc-list` plan rests on a
passed **WC** pilot, a `wn` plan on a passed **WN** pilot (section 12.5). The WC pilot is a **plain**
run's: the first WC plan named must be a plain (`kind: wc`) pilot, judged, its plan unchanged since - a
list run is approved by it and can **never be it**, because a judged pilot of Phase-4 texts measured no
March text and must not approve plain chunks of March texts (refused: "the first WC plan named is a plain WC
run's pilot, not a site-list run's"). A list run may itself be a pilot (`export --sites F --pilot 20 --seed S`,
judged by section 4's judge, named after the plain pilot) if a measurement of Phase-4 texts under this
check is wanted before the rest is written; a list run needs no pilot of its own to be written.

### 11.4 A text of lane W or S is judged on its pinned article (decision O33, 2026-12-21)

Under the questions above a Wikipedia sentence stayed only when a second source supported every claim of it, and
the agent was told that a web check had found an error, whether one had or not. That kept 32 % of the sentences. A
list run exported since 2026-12-21 records `rule: O33` per text of lane W or S (and in `POPULATION.json` when it
asks one) and takes the texts of `wc/prompts_pinned.py` for check, verification, judge and briefs. Every other
marking, and every run exported before, keeps its questions byte for byte.

- **A sentence goes for three reasons only:** a source contradicts it, it is about another place (`contradicted`,
  `other-place`: each with a quote), or it has lost its referent (`referent-lost`, no quote). "Unsupported" is no
  reason; the parser refuses it. A drop whose quote code does not find does not count: it is asked again once,
  then the sentence is `unverified` and the site is not written.
- **The verifier and the judge have the same rule**: only a WRONG whose quote code finds takes a sentence; an
  UNSUPPORTED, or a WRONG on a quote no page holds, is recorded and takes nothing (`wc4.proven_verdict`).
- **`unproven-drop`** (`SUMMARY.json` `not_planned`): the text would have lost a sentence for a reason the rule does
  not know, or a verifier cleared it. It stays as it is. The writer and the acceptance ask the same of the evidence
  (`wc4.pinned_problems`, decision text `wc4.EVIDENCE_DECISION_PINNED`).
- **What a reader looks at** (`SUMMARY.json` `pinned`): `referent_lost` lists the planned sentences that went without a
  quote, on one agent's word; a site named in the run's `HOLD.txt` is not planned (`held`). `proven_but_unwritten` lists
  the `unproven-drop` and the held sites in which a found quote did prove an error: a new list run asks them again.
- **The offline review's findings come in as defects:** `review-defects --findings F --review REVIEW.jsonl --out D` writes them as
  `DESCRIPTION_DEFECTS` lines (stage `site-review`), then `defect-sites` and `export --sites --defects` as in 11.3.
  The question says that an agent read the text offline without a web check; a line that comes from a web check
  says so itself. A finding holds only for the text the review read (`REVIEW.jsonl`, `description_sha256` per site and
  round): one about another text than the live one is left out and counted (`text-changed-since`).

## 12. Lane WN: a description for a site that has none ("Neu aus Webquellen", 2026-10-01)

Owner decision (4): a site left without a description gets a short one that an agent writes **only from
sentences it supports with verbatim quotes from reputable web pages**; checker and verification as for
the cards, AI-marked, then it gets a teaser card (lane WB). (2): a site the research cannot source stays
without a description - the owner gets the list. (1): Wikipedia/Wikidata suffice as the one source of a
sentence.

### 12.1 The population (measured read-only, 2026-10-01 10:24 UTC)

Curated, not retired, description NULL or blank (`wc4.is_empty`): **1 site** - Cave of Salemas
(`474fa9e0-74cc-4a87-9cac-dd7dbe83ddd5`, Portugal, `raw_data` NULL), the one the WC pilot cleared
(`phase4wc:p4wc-4003:chunk-0001`, `WC/description-clear`). 4,905 curated sites are not retired; 0
hold a blank description; 99 are retired; 4,904 hold a description. The count grows as lane WC writes: the
three WC pilots of 2026-09-27 cleared 5 of 60 sites (8.3 %, 2 + 2 + 1), the plain run's population is now
2,104 sites, so **an estimate - not a measurement - is about 175 more (100-250)**. Measure again after
the last WC step: `$C read ...`, then `cli.population(rows, excluded=set(), earlier=set(), kind="wn")`
(or the export's `POPULATION.json`: `population`). A site with a description is `has-description`, one
carrying a WC key without a description `stale-keys` (a broken state of another lane: never asked), a
retired one `retired`.

**A staged D57 site** (orchestrator decision O12 of 2026-11-10, `docs/procedures/INSERT_SITES.md`
section 6): the insert lane creates its sites hidden - `scope_status = 'retired'`, a `scope_reason`
beginning `D57 staged:` - and lane WN writes their description before the scope lane shows them.
`read` holds each row's `scope_reason` beside its `scope_status` for that (`cli.WC_SQL`,
`cli.staged`), and exactly one kind of run asks such a site: a WN run whose list names it,

    $C read   --run-dir R
    $C export --run-dir R --handoff H --wn --sites INSERTED_SITES.txt --pilot 20 --seed S

`--sites` makes the listed sites the frame of the WN population (`POPULATION.json`: `kind` `wn`,
`list` the file and its sha256); the pilot draws from them, and a later chunk names the pilot in
`--after`. A WN run without the list lists a staged site `retired`, and so does every other kind of
run that names it (plain, site-list, lane E) and every repair pass (`cli.hidden`). The read must be
made by code that reads the reason - the criterion is the column, not the date: a `ROWS.jsonl`
written by a checkout without it holds the status alone and cannot say whether a retired site is
staged. A WN run whose list names a retired site of such a read is refused at the export
(`the read holds no scope_reason for the retired site <id>`; nothing is written): run `read` again
with this code, then the export. No other run asks the question, so a run of another kind made on
such a read keeps its population. Everything after the
export - the write round, the verification, the build, the judge, the gate - is unchanged; the gate
has no scope condition of its own, so the description is written while the site is hidden.
Tests: `tests/remediation/test_wn.py` (section "a staged D57 site"); mutation cases
`phase3/mutation_sweep.py "wc wn staged"` (10 of 10 caught on 2026-11-11).

### 12.1a The first WN run, measured (2026-10-06, `runs/wn-2026-10-06`)

The population measured on 2026-10-06 18:25 CEST: **26 curated, not retired sites with a blank
description** (the 27th is a retired one). The whole chain, mcode for every stage:

| stage | measured |
|---|---|
| population, pilot `export --wn --pilot 20 --seed …` | 26 sites, 4 batches of 5 |
| write round, 4 agents, `mcode-write-wn-NNNN` | 20 answers, **86 sentences** |
| `import` (fetches all 29 quoted pages itself) | 86 KEEP, 0 dropped, 1 site without sentences |
| `verify` (4 agents, `mcode-verify-verify-NNNN`) | 19 sites, **81 SUPPORTED, 5 WRONG**, 0 incoherent |
| `verify2` (5 sites a dropped sentence touched) | 16 SUPPORTED, 2 WRONG, 2 cleared, 3 verified |
| `build --first-batch 4325` | 15 sites kept whole, 3 cleared, **75 sentences** |
| `judge` (4 independent agents) | **passed**: 0 WRONG, 0 unsupported (share 0.0), 0 incoherent; 6 `drop_wrong` |
| gate, batch `p4wc-4325` | 34 rows / 17 sites, written and accepted as step 12, **0 deviations** |

The five WRONG sentences the verification found were real defects, not formatting: *Paro*'s height
(75 t against 82 t), an excavation year (1972 against 1976), two Nyons distances. The judge confirmed
none of the 75 kept sentences.

**The gate's plan chain is not every earlier plan** - it is every plan *the apply root holds*, and
only those whose judge passed. `pilot-2026-09-27` and `-27b` are pilots whose judges did not pass
(`RESULT.json: passed false`), so their outcomes were never written and their plans are **not** in the
root: naming them makes the gate refuse the whole chain (*"its outcomes are never written"*). The
chain that works starts at `pilot-2026-09-27c` (`passed true`), then the two mass runs.

**Run the acceptance from the checkout that has `main`.** `verify_writes4.py` reads
`phase4.model4.AI_SYSTEMS`, and the allow-list of AI disclosures grew with the owner's model decisions
(`AI_SYSTEM`, the combined Claude+MiniMax string, since 2026-10-03). A checkout behind that commit
sees every re-checked row as a deviation - 209 of them on 2026-10-06, all of them historical rows, none
of them this run. The same command from the current checkout reports `0 deviation(s)`.

**What the lane wrote around it.** Writing the last 822 planned rows of the 2026-09-27 campaigns also
applied **19 sites' `WC/description-clear`** - a site the earlier checker had emptied, written today
because that batch had never landed. So the number of curated sites without a description went 26 →
**28**: 17 filled by this run, 9 left empty by the lane's own verdict (1 site the research could not
source, 3 cleared by verification, 5 by the judge), and 19 cleared by the earlier campaign. Every one
of the 28 has a journal row saying so; none of them is a lost write.

### 12.2 The write round

`export --wn` records `kind: wn` and exports **round 1 as the write round** (stage `write`, batches
`wn-NNNN`, `prompts_sonnet.WRITE_QUESTION`, 5 sites per batch): the site block (the stored values identify
the site, they are no evidence) and the rules. A Sonnet agent answers one JSON object per site
(`answers.parse_write`):

- **2 to 6 sentences**, each `{text, quotes, note}`; or **no sentence** (`"sentences": []` and a note)
  when no reputable page supports two - the site then stays empty;
- each sentence is **one** sentence of 25 to 400 characters (`wc4.sentence_problems`: capital or digit
  first, `. ! ?` last, not garbled, no double space), with **1 to 4 quotes** in the check answer's shape
  (an http(s) URL not denied by `licences.deny_family` - ancientnerds.com, AI aggregators, Wikipedia
  mirrors, blocked domains -, no `utm_`, a title, a quote of 20 to 500 characters);
- no citation marker (code adds `[n]` from the quotes), no pronoun opening or "it/they" subject after the
  first comma (`sentences.leans_on_predecessor`: the verifier may drop the sentence before it), no
  sentence twice, and the sentences must split back into exactly themselves as one text
  (`wc4.checked_sentences`);
- **its own words**: a sentence that shares a run of **12 words** with one of its own quotes is refused
  (`answers.MAX_SHARED_RUN`, a design number measured on no corpus: a pasted Wikipedia sentence would be an
  uncredited CC BY-SA copy, since lane N shows no attribution line).

`check-answer` (the agent's aid) runs the same parser, fetches every quoted page into the batch's own
store and prints each sentence's outcome and the description the answer would leave; it records nothing.
Verified live on 2026-10-01 against en.wikipedia.org (Cave of Salemas, an answer written by hand, nothing
written anywhere): three sentences counted, and a quote not on the page was reported `DOES NOT COUNT ...
(not found)`.

`import` validates the round, rebuilds every prompt byte for byte, **fetches every quoted page itself**
into `<run>/pages/` and checks every quote exactly as the check does (`answers.quote_outcomes`: found,
title on the page, no mirror), then records each written sentence as a `KEEP` on its quotes in the check
round's own format (`round-1/ANSWERS.jsonl`, `REASK.json` empty) and the sentences in `DRAFTS.jsonl`
(`read_sites` merges them in). **No re-ask**: a written sentence whose quote the import did not find is
dropped (`unverified`); a malformed answer **refuses the import** (the message names the file: delete it
and have the batch agent answer again) - it is never read as "empty". The summary prints
`sites_without_sentences`.

### 12.3 Verification, build, the text

Unchanged WC machinery over the written sentences: `verify-export` (stage `verify`, a **new** Sonnet agent
per batch of 5 sites; the question `VERIFY_QUESTION_WN` says the text was written, not checked; SUPPORTED,
UNSUPPORTED, WRONG per sentence and coherence), `verify2` for a text a drop changed, `build`. The import
refuses a verifier whose name wrote or verified the site. The text is the verified sentences in order, each
with one `[n]` per distinct page of its quotes, and `description_citations` the pages (`wc4.compose`).

- **A site whose text ends empty is not planned**: `SUMMARY.json` `not_planned.empty` and `FINAL.jsonl`
  `planned: false` list it; nothing is written for it. That is the owner's list; print it with names:
  `$PY -c "import json;[print(f['site_id'],f['name']) for f in map(json.loads,open('$RUNS/$R/FINAL.jsonl')) if not f['planned']]"`.
  The plan loader refuses a plan that carries such an outcome (`write4.load_wc_plan`).
- `raw_data` after the write: the old object less WC's three keys, plus `description_citations`,
  `_description_check` (v2; `checked_sha256` is the sha256 of the empty text - or of the blank string the
  site held -, `verifiers`, `verified_sha256`) and **`_description_provenance`**
  `{v:1, lane:"N", ai:"generated", ai_system: model4.AI_SYSTEM, basis, desc_sha256}`
  (`model4.WebProvenance`; a site with a `raw_data` of its own keeps every other key). The journal
  evidence records the marking `none` and `checked: null` (or the blank string).
- **Disclosure** (EU AI Act): every reader derives it through `api/services/description_provenance`
  (`/api/sites/{id}`, the SSR payload, the public v1 API): `descriptionAi: generated`, the existing AI
  footnote, **no licence, no attribution line, no card key** (lane N is in `NO_LICENCE_LANES` beside L).
  The page lists the quoted pages as the description's sources.

### 12.4 The writer and what it holds for an empty old value

Same writer group WC (`phase4wc`, `p4wc-NNNN`): `plan_wc` plans the description row with **old value
NULL (or the blank string, exactly as the read found it)** and the raw_data row; the premise is the
description and its own state in `raw_data` held - a text that arrived since, a description state that
moved (citations, a check record, a provenance), a NULL read that is now blank (or the other way round), a
vanished site: `moved-since-check`, refused before anything is rendered (a key of another lane that moved
is kept and the row planned over the live raw_data, 15.10)
(`tests/remediation/test_wn_write.py`). The transaction's guard 4 (`IS DISTINCT FROM`) holds the NULL
old value; invariant 5 holds the check record's hashes; **invariant 6 holds the provenance to the lane the
evidence's marking calls for** (N for a lane-WN text, L for a March text, the old lane for a Phase-4 text),
a `CASE` over the plan table's evidence, guarded so the cast of `old_value` is only evaluated for a
raw_data row. The read-back and the acceptance hold each written site to `wc4.wc_problems(...,
marking=<the recorded marking>)`; the acceptance reads the markings from the last WC journal evidence of
each site (`verify_writes4.wc_markings`).

**A site the WC pilot or a chunk cleared is written twice by the lane** - the main WN population is exactly
those sites (a clear is `description` -> NULL under `phase4wc:p4wc-A:chunk-0001`, the WN text is NULL ->
text under `phase4wc:p4wc-B:chunk-0001`). Per site and column the planned rows chain (each old value the new
value of the row before), which the gate and the acceptance accept as one cell with two writes
(`write4.wc_sites_planned_twice`, `verify_writes4.accept4`; reproduced and fixed 2026-10-01, review of the
same day): the earlier batch is already written and re-plans the rows it was written from (the live pair is
its outcome), the WN batch plans its own over the cleared pair, the acceptance matches each journal row to
the planned row of its transition, judges a foreign write between the two as `CHANGED LATER ... wrote
between`, a third write beyond the plan as before, the evidence of the **standing** writes only (a reverted
WN chunk leaves the clear's evidence), and a planned row of the chain not written yet as untouched (a
deviation under `--complete`). Two chunks that claim one old text (two identical clears, two rewrites of one
text) are still `PLANNED TWICE` and stop the gate. Name **every** earlier plan of the lane in `--wc-plan`,
the WC pilot first.

**First execution on a real Postgres** (2026-10-01, a throwaway `postgres:16-alpine` container, no host
port, synthetic rows of the test fixtures, migrations 0017/0018/0022; `tests/remediation/
pg_throwaway_check.py`): the rendered apply and rehearsal, the reversal's proof and its committed
reversal all ran - the WN chunk wrote lane N over a NULL and a blank old value and the reversal restored
both, the list chunk kept lane W, and a statement edited to write lane S stopped at invariant 6 ("1
site(s) break the provenance or clear invariant"). Production's own `--rehearse` (ends in ROLLBACK) is
still the first run against its data. The script now starts and removes **its own** container (a random
`wn-sqltest-<hex>` name, no argument, nothing published): it drops and truncates the tables it creates,
so it must never be pointed at an existing container (`tests/remediation/pg_throwaway_check.py`, rerun
2026-10-01 after the change: `ALL OK`).

### 12.5 The pilot (20 sites) and its independent judge

`export --wn --pilot 20 --seed <S>`; the answers, import, verification and build as above; then **WC's
independent judge**, as in section 4 step 1: `judge-export` (a question per site that has at least one
written sentence - `JUDGE_QUESTION_WN`, the same answer shape), `judge-brief` (a fresh Sonnet agent per
batch: none that wrote or verified any site of the run), `judge-import`. **`J_THRESHOLDS` are unchanged
for WN** (`{"wrong": 0, "unsupported_share": 0.05, "incoherent": 0}`: no kept sentence the judge shows
WRONG with a found quote, at most 5 % UNSUPPORTED, no incoherent text; `DROP_WRONG` is reported, not
gating). The pilot's sites that ended empty are in `SUMMARY.json` (`not_planned.empty`): an empty site
loses no truth, but **a pilot in which most sites ended empty measured nothing** and cannot approve a mass
plan. Two numbers say so, stated here (`cli.WN_PILOT_SITES`, `WN_PILOT_MIN_WITH_TEXT` - design numbers, not
owner decisions, measured on no corpus):

- **size**: a WN pilot draws exactly **20 sites, or the whole population when it is smaller** (`export
  --wn --pilot N` refuses any other N; the gate refuses a plan whose pilot drew another number);
- **minimum sample**: the judge's verdict **fails** unless at least **half of the drawn sites (10 of 20)**
  ended with a text the independent judge judged, and at least as many kept sentences as that number
  (every judged text keeps at least one). `RESULT.json` records `measured.drawn` and `measured.minimum`; the
  gate checks the same minimum again on the recorded measurement (so a forged `passed` does not pass). With 19
  of 20 sites empty the verdict is a failure whatever the one judged text is (`tests/remediation/test_wn.py`).

If a pilot fails on the minimum the write question or the sites need a look before a new pilot with a new
seed.

**The gate** (`cli.pilot_approval`) refuses a WN mass plan until a WN pilot passed: per kind of text the
first plan named is a pilot run's, its `judge/RESULT.json` says `passed: true` on exactly that plan
(`plan_sha256`), and a WC pilot never approves a WN plan, nor the other way round; the gate prints each
approving pilot with its RESULT.json sha256. If the population is smaller than 20 (it is 1 today), the
pilot is the whole population and nothing is left for a mass run - run lane WN **after the last WC step**,
and let the pilot be a draw of the then ~175.

### 12.6 The runbook

    R=wn-2026-10-DD                                                 # variables as in 11.3
    $C read --run-dir $RUNS/$R
    $C export --run-dir $RUNS/$R --handoff $H/wn-$R-w --wn --pilot 20 --seed <S>   # the pilot
    #   per batch wn-0001.. one Sonnet agent, whose whole instruction is
    $C brief  --run-dir $RUNS/$R --handoff $H/wn-$R-w --batch-id wn-000N
    $OH validate --dir $H/wn-$R-w
    $C import --run-dir $RUNS/$R --handoff $H/wn-$R-w               # fetches into $RUNS/$R/pages
    $C verify-export --run-dir $RUNS/$R --handoff $H/wn-$R-verify   # new agents: verify-brief, validate
    $C verify-import --run-dir $RUNS/$R --handoff $H/wn-$R-verify   # prints to_verify2
    #   to_verify2 > 0 (once): verify-export --handoff $H/wn-$R-verify2 ... verify-import
    $C build  --run-dir $RUNS/$R --first-batch $((LAST + 1))        # LAST as in 11.3
    $C judge-export --run-dir $RUNS/$R --handoff $H/wn-$R-judge     # RESULT.json, JUDGE_EXIT=
    #   per judge batch a fresh agent: judge-brief ..., validate, then
    $C judge-import --run-dir $RUNS/$R --handoff $H/wn-$R-judge
    PLANS="--wc-plan <every earlier WC plan, the WC pilot first> --wc-plan $RUNS/$R/WC4.jsonl"
    $G $PLANS; $G $PLANS --rehearse; $G $PLANS --apply --step 100
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-wn-pilot.log; $G --accept $L/accept-wn-pilot.log

The apply root is the lane's one: **every** plan whose batches are in it is named (the gate refuses a
root holding a plan not named), in run order - the WC pilot first, the WN pilot first among the WN plans.
The mass run is chunks of a few hundred sites exactly as section 3 (`export --wn --limit N [--after ...]`,
no judge of its own), each chunk's `--first-batch` past every earlier plan, each written in steps of at
most 100 sites and accepted with 0 deviations.

**Order of the work.** (1) lane WC written and accepted; (2) **this branch deployed and live** - the API
must know lane N (`NO_LICENCE_LANES`) *before* the first WN write, or `description_disclosure` raises on
those sites' pages (`provenance["licence"]`): after the deploy check `commit` of
`http://localhost:8000/` is the merged commit; (3) the WN pilot, judged, written, accepted; (4) the
chunks; (5) lane WB writes each new text's teaser card (basis `WC`: the check record hashes the text),
then WF.

**The gate holds step (2).** `write_gate4 --group WC` refuses - in a dry run, a rehearsal and an apply
alike, before anything is rendered - any plan with a text of lane N (a recorded old marking `none` or
`web`) unless the live API's commit contains the lane-N change: it reads `commit` at `/` of the API on the VPS
(`ssh <host> curl -s http://localhost:8000/`, the deploy's drift-guard field), finds the commit that added
`NO_LICENCE_LANES` to `api/services/description_provenance.py` in this checkout's history (`git log -S`,
never a typed sha; an uncommitted change is refused) and requires `git merge-base --is-ancestor <that> <live>`.
Output: `lane N: the live API runs <sha>, which contains <sha> (NO_LICENCE_LANES)`, or `... does not contain
...: Deploy first and check the commit at /`; a live commit this checkout does not know is refused with
"git fetch, then run again". A plan of March or Phase-4 texts never asks (`tests/remediation/
test_wn_write.py`).

**Undo**: `revert4.py --stamp-like 'phase4wc:p4wc-NNNN:%' --rehearse` / `--apply`, `--site <id>` for one
site: the reversal writes NULL (or the blank string) and the old `raw_data` back (`tests/remediation/
test_wn_write.py`; the real-Postgres run above). If a written batch is reverted before its acceptance:
`$G --close-reverted`. A WN text that turns out wrong later is a **site-list run** (section 11,
marking `web`), not a hand edit.

### 12.7 The second contract: repaired, not cleared; judged whole (decision O32, 2026-12-21)

Both December pilots failed on the first contract: ten kept sentences that the judge called WRONG or
UNSUPPORTED (mostly one page's figure given as settled), and 23 true sentences thrown away, 21 of them
because the second verifier doubted another sentence and the whole text was cleared. `export --wn` now
exports **contract 2** (`cli.WN_CONTRACT`, recorded in `POPULATION.json` and per site). A run exported
before keeps contract 1, its texts and its gate, byte for byte (12.1 to 12.6).

| step | contract 1 | contract 2 (`prompts_o32`, `answers_o32`) |
|---|---|---|
| write | "Prefer Wikipedia", 2 to 6 sentences | two witnesses, or whose claim it is, or left out; looks for a disagreement first; sentence 1 is what and where; 4 to 8 sentences, at least 2; gets the leads |
| figure in the answer | not checked | `check-answer` refuses a figure on one witness without `attributed_to` (all of Wikimedia is one witness, and so is one organisation) |
| verify | WRONG only against a contradiction | "disputed and given as settled is WRONG"; `proposed` wording per objection |
| a verifier's doubt | drops, then `verify2` clears the site | first text: the site goes to the repair; repaired text: the sentence is dropped, the rest stands |
| judge | a pilot, 0 WRONG | every planned text; what is not SUPPORTED is taken out |
| gate | a passed pilot first | the run's own `judge/O32.json`, no pilot |

**A repair is a run of its own** (`revise-export`, `wc/repair.py`): its round 1 (stage `revise`, batches
`rv-NNNN`) shows the text with its quotes and every objection with its quote, and after it the run takes
the commands of any WN run. So no recorded run is ever changed. One repair run takes the texts of several
source runs; each source records once where they went (`REPAIR-verify.json`, `REPAIR-judge.json`). There is
one repair after the verifier and one after the judge. A text the last judge still leaves with fewer than
two sentences, without one that names the site, or incoherent, stays out. The evidence of a repaired text
names every answer since its first draft, so none of those agents may verify or judge it again, and the AI
disclosure names their models.

    R=wn-2026-12-DD
    $C read   --run-dir $RUNS/$R
    $C leads  --run-dir $RUNS/$R --runs-root $RUNS [--findings F] --out $RUNS/$R/LEADS.jsonl
    $C export --run-dir $RUNS/$R --handoff $H/$R-w --wn --leads $RUNS/$R/LEADS.jsonl [--sites F] [--limit N [--after R0]]
    #   per batch one agent (brief), opus_handoff.py validate, then
    $C import --run-dir $RUNS/$R --handoff $H/$R-w
    $C verify-export --run-dir $RUNS/$R --handoff $H/$R-v ; # verify-brief, validate, verify-import: ONE round
    $C build  --run-dir $RUNS/$R --first-batch N             # not_planned: empty, to-repair
    #   the repair after the verifier: a run R1 of the texts in to-repair
    $C revise-export --run-dir $RUNS/$R-r1 --handoff $H/$R-r1-w --from $RUNS/$R --after verify
    #   brief, import, verify-*, build (its own --first-batch) as above
    #   then for R and for R1 each: the judge of every planned text, and its drops
    $C judge-export --run-dir $RUNS/$R --handoff $H/$R-j      # judge-brief, validate, judge-import
    $C judge-drops  --run-dir $RUNS/$R                        # dry run; then --apply (always, also without drops)
    $C build        --run-dir $RUNS/$R --first-batch N        # again, the same N: the plan the gate takes
    #   the repair after the judge: a run R2 of what O32 left out of R and R1; then as R1, and no further
    $C revise-export --run-dir $RUNS/$R-r2 --handoff $H/$R-r2-w --from $RUNS/$R --from $RUNS/$R-r1 --after judge

A run in which no text is planned has no judge: go from `build` to `revise-export --after judge` (an R1) or
stop. The gate takes the plans as in 12.6, in any order among the WN plans, and prints `every text judged,
written on decision O32`. `judge-import` measures as before and fails only on a judge who is not
independent.

### 12.8 A flawed text is replaced, not patched (decision O34, 2026-12-22)

The chain of 12.7 over sites that **have** a text of lane L or N, or of any other lane one under 300 characters or one
of which no sentence stands. The old text stays live until the new one is written; the write is one journalled change
old to new.

    $C replace-sites --run-dir $RUNS/$R --findings F --review REVIEW.jsonl [--thin] --out LIST    # LIST, LIST.reasons.jsonl, LIST.report.json
    $C export --run-dir $RUNS/$R --handoff $H/$R-w --wn --sites LIST --replace LIST.reasons.jsonl [--leads L]
    #   from here on every command of 12.7, unchanged

- **The reasons** (`{site_id, desc_sha256, reason, flawed}`, one row per listed site) say why the text is replaced and
  which of its sentences have a finding. `replace-sites` writes them from the site review's description findings
  (and, with `--thin`, for every other text under 300 characters); another source writes the same four keys. A text
  that does not read as one is listed with **every** sentence in `flawed`: no sentence of it stands as a description,
  so the new text has only the floor of two to pass, and a longer Wikipedia-based text is replaced as well (a list run
  drops sentences and cannot make a text of them that says what the site is).
- **Refused, by reason:** `text-changed-since` (the reason was written about another text), `phase4-text` and
  `unclaimed-text` (300 characters and more with a sentence that stands: a list run repairs them), `too-many-sound-sentences` (more than the
  eight a new text may have), and what no list run can read (11.1; an enriched text is `enriched-text`).
- **The bar:** the new text needs at least as many judged sentences as the old one has without a finding, else
  `fewer-than-the-old-text` and nothing is written. The writer is told the bar (never under two) and, apart from it, how
  many sentences of the old text have no finding (`prompts_o32.REPLACES`), and gets the
  old sentences as leads. Build, `judge-drops`, writer and acceptance ask it (`wc4.replacement_problems`). Such a site,
  one without a new text and one whose text stays incoherent keep the old text; sentences proven wrong in it are then
  dropped by a list run (`review-defects --only`, `defect-sites --proven-only`).
- **What is written:** lane N's provenance and citations over the new text, the check record of the new run in place of
  the old one, evidence decision `wc4.EVIDENCE_DECISION_REPLACE`, `evidence.marking` = the old marking plus `replaced`
  (`{reason, of, flawed}`). `wc4.written_marking` is the one place that says which lane the written text is.
  Invariant 6 holds such a row to lane N, to a description and to a provenance (its expression ran on production's
  Postgres in a read-only transaction over CTE rows, 18 cases; `pg_throwaway_check.py check_replacement` runs the whole
  transaction where Docker is up).

Measured 2026-12-21 23:41 UTC, 4,866 visible sites (4,543 with a text, 1,041 of them under 300 characters):

| run | accepted | refused |
| --- | --- | --- |
| `export --wn` | 323 | `has-description` 4,543 |
| `export --wn --replace` | 2,051 (L 1,800, W/S 233, N 14, `march-unmarked` 2, `unclaimed` 2; all 1,041 thin ones among them) | `phase4-text` 2,489, `unclaimed-text` 2, `provenance-misaligned` 1 |
| `export --sites` | 4,542 (W/S under O33 2,722, L 1,800, N 14, `unclaimed` 4, `march-unmarked` 2) | `no-description` 323, `provenance-misaligned` 1 |
| `export --enrich --sites` | 4,535 (W/S 2,722, L 1,799, N 14) | `no-description` 323, `no-provenance` 6, `base-not-enrichable` 1, `provenance-misaligned` 1 |

"Accepted" is what the text's state allows with no finding named; a site is still listed for a reason.

## 13. Gates of the code, what changed, known limits (2026-10-01, worktree `wip/wn`, base `wip/model-stamp`)

**Code.** New: `scripts/remediation/wc/prompts_sonnet.py`; `tests/remediation/test_wn.py`,
`test_wn_write.py`, `test_wc_list.py`, `test_wn_model.py`, `wn_fixtures.py`, `pg_throwaway_check.py`
(not collected), `tests/api/test_wn_disclosure.py`. Changed: `wc/cli.py` (kinds, `--sites`, `--wn`,
`defect-sites`, kind-aware `pilot_approval`), `wc/answers.py` (`parse_write`, `trims`),
`output/remediation/tools/verify_writes4.py` (`wc_markings`, marking-aware invariants),
`api/services/description_provenance.py` (lane N: no licence, no card key), the mutation sweep (8
re-anchored cases, new `WN_MUTATIONS`), the fake psql of `tests/remediation/phase4_write_fixtures.py`
(invariant 6 by marking) and one re-pinned SQL hash in `test_phase4_wc_write.py`.
**`scripts/remediation/phase4/` (hashed by mass4) changes in three files - say so at the merge:**
`model4.py` (`Lane.N`, `WEB_BASIS`, `WebProvenance`, `provenance_from_dict`; `LANE_AI`, `LANE_CHANGES`,
`ASSIGNED_LANES` untouched), `wc4.py` (the markings `phase4`/`web`/`none`, `old_marking(listed=)`,
`filtered_provenance`, `provenance_after`, `written_raw_data`, `wc_problems(marking=)`,
`disclosure_problems`, `check_record(checked=None)`, `evidence_problems`), `write4.py` (`plan_wc`'s
`written-by-p4` rule, `_phase4_problems`, `load_wc_plan`'s empty-WN refusal, invariant 6, the read-back).
So: merge into a tree only when no mass4 run executes from it (as section 8 says of WC).

**In-flight runs are not disturbed.** `prompts.py` is untouched (the exported prompts of
`mass-2026-09-27-01..05` rebuild byte for byte, their verify prompts come from the same templates the
sealed pilot judged); a run without `kind` is a plain run; no file under `output/remediation` of another
lane was edited.

**Known limits.**
- The 12-word copy limit is a design number; the verifier, not code, judges that a sentence says what its
  quote says.
- A Phase-4 text keeps its attribution only through `filtered_provenance`; a text whose published
  sentences cannot be matched to the checked ones one for one is not asked (1 of 2,781 today).
- Independence of writers, verifiers and judges is procedural, as in section 8 (names compared, each batch a
  new agent).
- A list run over Phase-4 texts is approved by the plain WC pilot (which it can never be, 11.3), which
  measured March texts; its own measure is the verification, and a `--pilot` inside the list is the optional
  extra.
- The agent, not code, decides whether a reported defect claim is settled (the question demands a note for a
  kept named sentence; code lists every standing claim in `defects_kept`).
- The WN minimum sample (10 judged texts of 20) and the 20-site pilot are design numbers.
- The gate's API check trusts `commit` at `/` of the live API and this checkout's history: it proves the
  deployed build contains the change, not that a page renders (check one page after the first WN write).
- The WN pilot cannot be drawn until lane WC has cleared enough sites (1 today).

**The independent review of 2026-10-01 and its fix round** (two reviewers, six findings; each reproduced
against the code before it was fixed):

| # | finding | outcome |
| --- | --- | --- |
| 1 (major) | the WN pilot gate had no minimum sample: `judge_result([])` passed, an empty site is not judged, so a "20-site" pilot that wrote for 1 site approved every WN mass plan | fixed: the pilot draws exactly 20 sites (or the whole smaller population), the verdict fails unless half of the drawn sites ended with a judged text and as many kept sentences, the gate re-checks it on `RESULT.json`; test with 19 of 20 sites empty (12.5) |
| 2 (major) | a list run never told the agent which claim the WB verifier found contradicted; the agent could quote the sentence's own Wikipedia article, KEEP, and the defect "did not reproduce" | fixed: `export --defects` puts claim, sentence, page and quote into the question (`CHECK_QUESTION_LISTED` gained `{defects}`, three new texts, re-pinned before any list run was exported); a kept text under a reported claim is `defect-kept` and `defects_kept`, the owner's list (11.1) |
| 3 (blocker) | the writer and the acceptance could not handle a cell two WC plans write (a WN text over a cleared site; a list run over a written text): `wc_sites_planned_twice` stopped the gate, and `accept4` gave PLANNED TWICE / WRITTEN TWICE / OTHER VALUE / CHANGED LATER | fixed in the lane's own cell logic, not by a second group: chained rows are one cell with two writes (12.4); tests write a clear and then a text through the gate and the acceptance, reverse the second, and keep every deviation for a foreign write between, a third write, a waiting chain under `--complete` and two claims on one old text |
| 4 (major) | nothing in code stopped a lane-N write before the API that knows lane N was deployed | fixed: the gate asks the live API's `commit` and refuses a lane-N plan unless it contains the change (12.6) |
| 5 (minor) | `pg_throwaway_check.py` took a container name and ran DROP/TRUNCATE in it | fixed: it starts and removes its own random-named container and takes no argument |
| 6 (minor) | a judged list pilot of Phase-4 texts could approve plain chunks of March texts | fixed: the first WC plan named must be a plain pilot; a list run can never be it (11.3); test for a list pilot followed by a plain chunk |

The mutation sweep: six anchors of the acceptance and the pilot gate moved with these changes and were
re-anchored, eleven cases were added for the new guards (`WN_MUTATIONS`).

**Gates measured on the final commit** (main venv; the worktree's `output/remediation` data absent, so the
data-dependent tests skip): full suite `8647 passed, 120 skipped, 57 deselected`; `ruff check` and `ruff format
--check` clean on every changed file; the mutation cases `mutation_sweep.py "wc " "audit-fix: E5" "p4 verify_writes4"`
- 237 of them, 6 re-anchored, 11 new, 1 re-pointed - all caught and the tree byte-identical afterwards; the
check prompts of `mass-2026-09-27-01..05` are built by unchanged code (`prompts.py` and the plain-run branch of
`check_prompt` are untouched); `tests/remediation/pg_throwaway_check.py` against its own throwaway Postgres:
`ALL OK`; read-only against the 2026-09-29 read of the main checkout: `defect-sites` over the six WB
`DESCRIPTION_DEFECTS.jsonl` (170 lines, 136 sites) and `export --sites ... --defects ...` gave 136 questions in
28 batches, every one with its reported claims (160 of 160 sentence-mapped claims matched their sentence, 10 are
unmapped). Nothing was written to production and nothing was run against it in this fix round.

## 14. Lane E: the enrichment ("Anreicherung", owner decisions D3, D4 and D21 of 2026-10-08; worktree `fix/db-final-p2-enrich`)

Owner decisions (`output/remediation/OWNER_DECISIONS_2026-10-08.md`): **D3** a thin description is enriched first, with
sourced sentences by the WN mechanics - never padding; **D4** each Shorts-pool site gets one sourced open question
with a verbatim quote, added to the description so the page pays the hook off; **D21** a disputed site's description
names both positions with sources, and its card asserts neither. Orchestrator decisions (`MASTER_PLAN.md`): **X1** the
sentences appended to a Phase-4 (W/S) text need a provenance that can say so - a new lane `E`; **X2** D21 applies to
shown sites, the retirements (Baltic Sea Anomaly, Yonaguni, the Bosnian pyramids, Richat) stand - **superseded by
D50 (owner, 2026-10-19)**: the six (`mechanical.lane.D50_DISPUTED_SITES`) return as disputed sites, so the
dispute screen, the repair passes and lane E ask them although retired (`disputes.screened`, `cli.hidden`), and
the scope lane shows them again only once their description is a lane-E dispute enrichment
(`WD2_SERVED_IMAGE_AND_SCOPE.md` 2.2). Every role answers on Opus 5.6 since owner decision D159 (2026-12-21,
`roles.ROLES`; no calibration is run for it: D154): the writer runs as the role `enrich_writer` (high), the verifier
as `web_verifier` (high), the pilot's judge as `pilot_judge` (xhigh), the dispute's adjudicator as `adversarial` (high).
The writer rode on `field_researcher` (D6's web research role) until 2026-10-09, when that role moved to Opus after
`fr-general-001` failed on Sonnet; the writing was never measured on Opus, so it has a role of its own
(`roles.ROLES["enrich_writer"]`: Sonnet 5.5 high until D153, calibration set `enrich-writer`). The dispute researcher
still runs as `field_researcher`. No MiniMax answer is ever counted (section 14.6).

### 14.1 The population

`export --enrich --sites F` asks the listed sites that can be enriched (`wc/enrich.py:classify`); the list is the frame
(pool-and-thin first, then the Shorts pool in fame order, D3/D4/D27). A listed site is asked when it is a curated, not
retired site whose shown text is a **basis** - a W or S text whose provenance hashes it, or a March (lane L) or lane-N text
that a sentence check hashes (`_description_check`, `desc_sha256` and `verified_sha256`) - and whose markers and
citations agree (`wc4.base_problems`: trimmed, ends on a sentence, markers numbered 1..N by first use, the list exactly
those N numbers with one URL each, the provenance's sentences matching the text's one for one). Listed and never asked,
each under its reason: `retired`, `no-description`, `enriched-before` (a text is enriched once), `no-provenance` (an
unclaimed text - HUMAN_ONLY D7: its origin is not provable, the AI footnote would be false or missing),
`provenance-unreadable`, `provenance-hash-differs`, `phase4-lane-not-enrichable` (lane T and R), `unchecked-text` (an
unchecked March or lane-N text: the new sentences would sit beside old ones nobody verified and the text would become a
card basis it is not - lane WC comes first), `excluded`, `earlier-run`, `base-not-enrichable`, `provenance-misaligned`.
A lane-E text is asked by no check and no list run (`enriched-text`).

### 14.2 The question and the answer

One Sonnet-high question per site (`prompts_enrich.ENRICH_QUESTION`, stage `enrich`, batches `we-NNNN`, 5 sites): the site
block (with the English Wikipedia title and the Wikidata item), the sentences it already has (context, no evidence) and the
classes it may take, in the order they are read: `fact` (up to 3, only a **thin** text - under `enrich.THIN_CHARS` = 300
characters, markers out - may take them), `dispute_a` and `dispute_b` (both positions or neither, only a site with a
dispute brief), `open_question` (at most 1, at most 220 characters, sourced by a quote in which a source itself calls the
matter open - "Never invent a mystery": no hook is the right answer for most sites). The answer
(`answers.parse_enrich`) is a write answer's shape with a `class` on each sentence: each sentence 25 to 400 characters,
one sentence that stands alone, 1 to 4 quotes of the check answer's shape, no citation marker, no run of 12 words of its
own quotes **or of a sentence the description already has** (`MAX_SHARED_RUN`), none twice, together at most 450 characters
(`MAX_ADDED_CHARS`); no sentence at all is an answer and leaves the site as it is. The numbers are design numbers,
measured on no corpus: the pilot is where they are measured.

### 14.3 The import, the verification, the build

* `import` validates the round, rebuilds every prompt, parses each answer (`parse_enrich`; a malformed one refuses the import
  - it is never read as empty), **fetches every quoted page itself** (`<run>/pages/`) and records every written sentence as a
  `KEEP` on its quotes in the check round's own format (`DRAFTS.jsonl` keeps text and class). No re-ask: a sentence whose
  quote is not found is dropped (`unverified`). **Every answer must name its role and the role's model**
  (`enrich.require_role`, `opus_handoff.py answer --role`): a plain name, a MiniMax stamp, Opus as the writer or Sonnet as
  the judge is refused.
* `verify-export` (stage `verify`, a **new** agent per batch, role `web_verifier`): the question shows the whole text -
  the old sentences (S, not under judgement) and the new ones (K, with class and the writer's quotes). SUPPORTED /
  UNSUPPORTED / WRONG per new sentence; an open question is SUPPORTED only if a reputable source itself calls the matter
  open; a dispute sentence only if the position is attributed to its holders and not stated as fact. `verify2` for a
  text a drop changed, drops only. A round's `text_sha256` is the sha256 of the **whole new text** (`wc4.compose(...,
  base=)` inside `run_verification`): what the verifier was shown and what the record hashes. Independence is by agent
  name without the role (`wc4.agent_name`): `enrich_writer:sonnet-x` and `web_verifier:sonnet-x` are one agent.
* `build --first-batch N`: the composition is `wc4.compose(decisions, quotes, base=)`: the stored text stays byte for
  byte with its `[n]`, the citation list keeps the stored entries verbatim, a page the base already cites keeps its number,
  every other page is numbered from N+1 by first appearance. A site that got no sentence is `not_planned.unchanged`
  (`FINAL.jsonl` `planned: false`, `cleared: false`): nothing is written for it. **A site with a dispute brief is
  written only with both positions kept** (owner decision D21: the description names both positions;
  `enrich.positions_kept`, since 2026-11-11): the writer gives both or none, but the import's quote check and each
  verifier drop sentence by sentence. One position kept without the other is `not_planned.dispute-one-position`,
  neither kept beside another new sentence `not_planned.dispute-no-position`. Nothing of such a site is written, its
  facts and its open question included: the verified text is the one with the single position in it, and any write
  would make the text an enriched one, which no later run asks (`enriched-before`, 14.1) - the site could never take
  its dispute text, and a D50 site would stay retired for good. Unwritten, the site stays as the read holds it and a
  new run asks it again. **The pilot's judge is not asked about such a site** (`cli.DISPUTE_UNWRITTEN`, 14.5). The
  scope lane's D50 gate reads the kept classes all the same (WD2 section 4). The check record is replaced by
  `raw_data._description_enrichment` (14.4); the journal evidence's `decision` is `wc4.EVIDENCE_DECISION_ENRICH` and its
  `enrichment` block holds the base (text and citations as stored), the old check record, each new sentence's class, the
  dispute brief and the thin flag - the database alone composes the text again (`wc4.enrichment_evidence_problems`).

### 14.4 What is written

* `raw_data._description_enrichment` v1 (`wc4.DescriptionEnrichment`, in `WC_KEYS`): run, writer disclosure, the base's
  sha256, sentence count and citation count, the old check record (`base_check`, unchanged: it describes the base), each new
  sentence's class, verdict, the citation numbers its markers carry and the sha256 of each verified quote, `desc_sha256`
  and `verified_sha256` (both the new text's), the verifiers. `_description_check` is removed (its record moved into
  `base_check`); `description_citations` is the base's list plus the new pages.
* Provenance by the base: a **W or S** text becomes **lane E** (`model4.EnrichedProvenance`: the Phase-4 record kept whole
  - attribution of the pinned revision, sources, verbatim spans - `lane: E`, `base_lane`, `ai: generated`, the change note
  "sentences selected, shortened and extended", `card: null`, and `added`: per citation of each appended sentence its
  position in the whole text, the citation number and the source - the pinned source's id (`W`) when the cited page is
  that source's own, else `E<n>`); a **checked March** text keeps **lane L** (hash moved; its `ai_system` is the March chain
  and the write that appended, `model4.legacy_enriched_ai_system`: "2026-03 enrichment chain (LLM; model per site not
  recorded); sentences appended by <the write's disclosure>" - D6, the stamp names the real model); a **lane-N** text keeps
  **N** (the `ai_system` names every model of both writes, `wc4.union_ai_system`). `api/services/description_provenance.py`
  names lane E in `ATTRIBUTION_LANES` (`ENRICHMENT_LANE`): the CC BY-SA attribution line stays and the existing AI
  footnote shows (D11 keeps the footnote off the site page; the Shorts note and the data stay true).
* **The transaction** (`write4._wc_invariants`, re-pinned): invariant 5 reads the enrichment record instead of the check
  record for a plan row whose evidence is an enrichment's (`CASE` on `p.evidence ->> 'decision'`), invariant 6 maps a
  `phase4` marking of that kind to lane E. **Executed on a real Postgres 16** (2026-10-09, `postgres:16-alpine`,
  `tests/remediation/pg_throwaway_check.py`, `check_enrichment`: a W text to lane E, a checked L text and a lane-N text
  rehearsed, written, journalled and reversed; an enriched text carrying the old lane stops at invariant 6, an enrichment
  record naming another verified text stops at invariant 5; `ALL OK`, WN and list runs unchanged). The plan rules
  (`validate_rows`) hold the pair, the provenance (`write4._enriched_problems`) and the verification, so nothing the rules
  refuse reaches the SQL.
* **The gate** (`write_gate4.py --group WC`) asks the live API's `commit` for lane E as it does for lane N: a plan with a
  W/S text becoming lane E is refused in a dry run, a rehearsal and an apply until the live API contains the commit that
  added `ENRICHMENT_LANE` (`git log -S`, never a typed sha). **Deploy first**, then check `commit` at `/`.
* **The card basis** (`teaser/run.py`): `E` is a basis lane (`BASIS_LANES`; `OWNER_LANE["E"]` = `WE`), and `check_desc_sha256`
  is `coalesce(_description_enrichment.desc_sha256, _description_check.desc_sha256)`, so an enriched L or N text is a
  basis through its enrichment record exactly as it was through its check record. Every enriched site with a WB card
  goes stale (`CP.stale` ties the card to `desc_sha256`): **the description wave precedes the card of each site**, and the
  static export (WF), Qdrant and IndexNow follow every description write.

### 14.5 The pilot and its gate

`export --enrich --sites F --pilot 20 --seed S` (exactly 20 sites, or the whole population when it is smaller; the same
minimum sample as WN: at least half of the drawn sites ended with a text the judge judged, and as many kept sentences).
`judge-export` asks every site that has at least one written sentence, **except a dispute site the build does not write**
(`not_planned.dispute-one-position`, `dispute-no-position`, 14.3; since 2026-11-11): the verdict approves the plan, so
sentences no one writes neither count toward the minimum sample nor fail the pilot. A pilot that leaves the judge no site
at all is refused at `judge-export` ("the pilot measured nothing"): it approves no plan, run a new pilot.
`JUDGE_QUESTION_ENRICH` shows the old text as context. The judge (a fresh **Opus** agent, role `pilot_judge`, xhigh) answers SUPPORTED / UNSUPPORTED / WRONG per kept new
sentence - and **INVENTED** for an open question that may be true but that no reputable source calls open (`parse_judge(...,
hooks=)` allows it for the hook only). Thresholds `cli.ENRICH_THRESHOLDS`: 0 WRONG with a found quote, at most 5 %
UNSUPPORTED, 0 incoherent texts, **0 hook invented**. `RESULT.json` records `measured.hook_invented`; `pilot_approval`
reads it again (a forged `passed` with a missing or non-zero count is refused), and a lane-E mass plan is approved only by a
**lane-E pilot** (own class `ENRICH`: a WC or WN pilot never approves it, nor the other way round).
**The writer is calibrated before the lane is approved** (`enrich.require_writer_calibration`, called by `pilot_approval`
for an ENRICH pilot): `output/remediation/calibration/` must hold a seal `enrich-writer` for role `enrich_writer`
(threshold at least 0.7, the role's registry entry unchanged since) and its passed verdict (`verdicts/enrich-writer.json`:
same role, model and threshold, no unanswered question, 0 false sources). The map's calibration - the 20 WN pilot sites
through the full chain plus a leave-one-out on about 40 sites whose descriptions already carry a sourced open question,
the sentence removed, recovery sealed at 70 % - lost its first half with the WN pilot (2026-10-24: the run lived in the
removed worktree `db-finish`, and it was MiniMax-judged, no ground truth under X6). The leave-one-out half is built by
`scripts/remediation/wc/enrich_calibration.py` (15.2): the production write question about each confirmed case's text
without its open-question sentence, and a sealed truth file (the sentence, the hosts it cited); the comparator
`enrich-recovery` measures the open question found again on a quote of one of those hosts. Until that verdict passes the
gate refuses every lane-E plan.

### 14.6 Roles, independence and what is not counted

Every answer of the lane names its role (`<role>:<agent>`) and the role's model; the importers refuse the rest. The writer,
the verifiers and the judge are different agents (compared without the role). A MiniMax answer is never ground truth
(master plan X6); an answer recorded before the registry has no role and is not counted here.

### 14.7 The dispute screen (D21, `wc/disputes.py`)

    D="$PY scripts/remediation/wc/disputes.py"
    $C read --run-dir $RUNS/$R                                  # one read (ROWS.jsonl)
    $D fetch-categories --run-dir $RUNS/$R                      # CATEGORIES.json: MediaWiki, 50 titles a query
    $D candidates --run-dir $RUNS/$R --wiki-cache output/remediation/final-2026-10-08/wiki_cache [--include F]
    $D recall --run-dir $RUNS/$R                                # the screen vs the known positives, bar 0.9
    $D export --run-dir $RUNS/$R --handoff $H/dispute-$R-r      # research: role field_researcher (Opus since 2026-10-09)
    $D brief --run-dir $RUNS/$R --handoff $H/dispute-$R-r --batch-id ds-000N     # per batch
    $D check-answer ... ; $OH validate --dir $H/dispute-$R-r ; $D import --run-dir $RUNS/$R --handoff $H/dispute-$R-r
    $D adjudicate-export --run-dir $RUNS/$R --handoff $H/dispute-$R-a            # Opus high, role adversarial
    $D adjudicate-brief ... ; $OH validate ... ; $D adjudicate-import --run-dir $RUNS/$R --handoff $H/dispute-$R-a
    $D outputs --run-dir $RUNS/$R             # DISPUTES.jsonl, DISPUTE_DEFECTS.jsonl, SUMMARY.json
    $D briefs --run-dir $RUNS/$R --for-run $RUNS/$E [--after $RUNS/$P] [--exclude X] --out B   # B, B.sites.txt, B.held.json

*Named sites* (`candidates --include F`, since 2026-11-11): `F` holds site ids, one per line; each is a candidate whatever
it carries, with the signal `named` beside its own (`by_signal.named`, and `include` with the file's sha256 in the printed
summary), and is researched like any other. D21 names Pantelleria Vecchia Bank Megalith
(`daa1ea4b-c002-4552-a4ef-45d996c6cea6`), which no signal flags. A named site the screen cannot ask - no curated row of the
read, retired and no D50 site, no description, a text that does not split - stops the command (`REFUSED: ... cannot be
asked (<reason>)`): take it out of the list and report it as not asked. `recall` measures the signals: a known name that is
a candidate by name alone stays in `missed` and is listed under `named`, so a list never passes the screen.

*The briefs of one enrichment run* (`briefs`, since 2026-11-11): `DISPUTES.jsonl` holds every confirmed dispute, an
enrichment run asks only some of their sites, and `export --enrich --disputes` refuses a file whole when one brief's site
is not asked. `briefs --for-run E` reads run `E`'s own read (`cli.py read`, made after the repair pass wrote) and decides
as `E`'s export will: the site is one a lane-E run asks (`cli.population`; `--after P` leaves out the sites of run `P` and
`--exclude X` the sites the file `X` names, as `export --after` and `export --exclude` do - **give `briefs` the same
`--after` and `--exclude` as the export**, or the export refuses the subset for the site it leaves out; held `earlier-run`
and `excluded`) and none of the brief's asserting sentences stands in the text (`cli.asserting_standing`). `B` gets
those briefs, unchanged and in the file's order (the export's `--disputes`), `B.sites.txt` their site ids (its `--sites`),
`B.held.json` every other brief with its reason: the population's own (`retired`, `no-description`, `unchecked-text`,
`no-provenance`, `enriched-before`, `excluded`, `earlier-run`, `base-not-enrichable`, ...), `no-curated-row`, or `asserting-in-text`
with the sentence numbers. It prints `usable` and the `pilot_size` a pilot of them draws. `DISPUTES.jsonl` is never cut by
hand.

*Candidates* (in code, shown sites only - retired ones are never listed): the description (`DESCRIPTION_PATTERNS`:
disputed, hoax, pseudo, natural, claimed, doubt), the English Wikipedia text of the shared cache (two hits of
`WIKIPEDIA_PATTERN`, `--wiki-min-hits`), the enwiki categories (`CATEGORY_PATTERNS`: Pseudoarchaeology, Archaeological
controversies, hoaxes and forgeries, Lost City of Z, Rock formations, the esoteric/unexplained family) and the site type
(anomaly, natural feature). Measured on the read of 2026-10-02 and the cache of 2026-10-08, **without** the categories: 226
candidates; **with the categories of the eleven known positives** 10 of 11 (Pantelleria Vecchia Bank, whose description
and article carry no signal, is the miss - the screen's bar of 0.9 is met by one name). The research then costs one answer
of the researcher role (`field_researcher`: Opus since 2026-10-09, Sonnet before) per candidate (plus the categories' roughly 90 MediaWiki queries).
*Research*: disputed or not; two positions (claim, holders, 1 to 4 verbatim quotes each) and the description sentences that
state one position as fact. The import fetches every page itself and checks every quote (`answers.quote_outcomes`); a
position with no checked quote ends the site as `unverified`. *Adjudication*: an independent Opus agent looks for the
reasons it is **not** a dispute; only `dispute` reaches the outputs. *Outputs*: `DISPUTES.jsonl` (briefs, `enrich.DISPUTE_KEYS`)
and `DISPUTE_DEFECTS.jsonl` (one `DESCRIPTION_DEFECTS.jsonl`-shaped line per asserting sentence).
*Feeding the lane*: (1) `cli.py defect-sites --defects DISPUTE_DEFECTS.jsonl --out F` and a `wc-list` run
(`export --sites F --defects F.report.json`, section 11.3): the dispute enters the check question as a reported claim
(`prompts_sonnet.DEFECTS_HEAD`), so the sentence that states a side as fact is dropped (Pantelleria states the 2015
reading as fact); (2) after that write and a fresh `read` of the enrichment run, `briefs --for-run` (above) and
`export --enrich --sites B.sites.txt --disputes B`: each listed site gets the dispute block and must name both positions
(`dispute_a`, `dispute_b`) or none. The export refuses a brief whose asserting sentence is still in the text and a brief
of a site it does not ask (`cli._read_disputes`); the subset holds neither. The build writes a dispute site only with
both positions kept (14.3). The card then asserts neither: the card contract allows "debated" only when
the description says so.

### 14.8 The runbook

    R=enrich-2026-10-DD ; F=output/remediation/enrich/$R.sites.txt          # one site id per line
    $C read   --run-dir $RUNS/$R
    $C export --run-dir $RUNS/$R --handoff $H/enrich-$R-w --enrich --sites $F --pilot 20 --seed <S> [--disputes D]
    #   a dispute run: F and D are B.sites.txt and B of `disputes.py briefs --for-run $RUNS/$R --out B` (14.7),
    #   run after the read; --pilot is the pilot_size it prints
    #   per batch we-0001.. one Sonnet agent, whose whole instruction is
    $C brief  --run-dir $RUNS/$R --handoff $H/enrich-$R-w --batch-id we-000N
    $OH validate --dir $H/enrich-$R-w
    $C import --run-dir $RUNS/$R --handoff $H/enrich-$R-w
    $C verify-export --run-dir $RUNS/$R --handoff $H/enrich-$R-verify       # new agents: verify-brief, validate
    $C verify-import --run-dir $RUNS/$R --handoff $H/enrich-$R-verify      # prints to_verify2
    #   to_verify2 > 0 (once): verify-export --handoff $H/enrich-$R-verify2 ... verify-import
    #   before the pilot can be approved: calibrate_claude.py seal/prepare/compare/verdict --id enrich-writer (14.5)
    $C build  --run-dir $RUNS/$R --first-batch <past every earlier plan, 4800+>
    $C judge-export --run-dir $RUNS/$R --handoff $H/enrich-$R-judge         # fresh Opus agents, role pilot_judge
    $C judge-import --run-dir $RUNS/$R --handoff $H/enrich-$R-judge        # RESULT.json, JUDGE_EXIT=
    PLANS="--wc-plan <every earlier WC plan, the WC pilot first> --wc-plan $RUNS/$R/WC4.jsonl"
    $G $PLANS; $G $PLANS --rehearse; $G $PLANS --apply --step 100
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-enrich-pilot.log; $G --accept $L/accept-enrich-pilot.log

The mass run is chunks of a few hundred sites (`export --enrich --sites F2 --limit N [--after ...]`, no judge of its own).
Order of the work: lane WC written and accepted (14.1: only a checked text is enriched); **the API with lane E deployed**
(14.4); the dispute repair pass and the enrichment pilot; the chunks; then lane WB's cards, then WF. Undo is `revert4.py
--stamp-like 'phase4wc:p4wc-NNNN:%'` (the reversal writes the old description and `raw_data` back).

### 14.9 Gates of the code, what changed, known limits (2026-10-09)

**Code.** New: `wc/enrich.py`, `wc/prompts_enrich.py`, `wc/disputes.py`; `tests/remediation/test_enrich.py`,
`test_enrich_model.py`, `test_enrich_write.py`, `test_disputes.py`, `enrich_fixtures.py`, `tests/api/test_enrich_disclosure.py`.
Changed: `wc/cli.py` (kind `wn-enrich`, `--enrich`, `--disputes`, the role checks, `ENRICH_THRESHOLDS`, the pilot class,
agents compared without their role), `wc/answers.py` (`parse_enrich`, the INVENTED verdict), `api/services/description_provenance.py`
(lane E), `output/remediation/tools/write_gate4.py` (the lane-E guard), `teaser/run.py` (basis, owner, SQL), the mutation sweep
(`ENRICH_MUTATIONS`, 13 needles re-anchored). **`scripts/remediation/phase4/` (hashed by mass4) changes in three files - say
so at the merge:** `model4.py` (`Lane.E`, `Changes.SELECTED_AND_EXTENDED`, `AddedSentence`, `EnrichedProvenance`,
`provenance_from_dict`), `wc4.py` (`ENRICH_KEY` in `WC_KEYS`, `compose(base=)`, `run_verification`/`apply_verification`
`base`, `Base`, `DescriptionEnrichment`, `enriched_provenance`, `enrichment_pair_problems`, `enrichment_evidence_problems`,
`agent_name`), `write4.py` (invariants 5 and 6, `_enriched_problems`). Merge into a tree only when no mass4 run executes.
The prompts of the earlier runs are untouched (`prompts.py`, `prompts_sonnet.py`): they rebuild byte for byte.

**Known limits.**
- The SQL of invariants 5 and 6 is pinned (`WC_SQL_PINS` re-pinned) and was run on a throwaway Postgres 16
  (`pg_throwaway_check.py`); production's own `--rehearse` (ends in ROLLBACK) is still the first run against its data.
- No plain WC, list or WN run asks an enriched text again: `_classify` lists it `enriched-text` and `old_marking` refuses
  it whenever `_description_enrichment` stands in its `raw_data`, whatever its marking (the check record moved into
  `base_check`, so the `checked-before` guard no longer sees it).
- The writer refuses a base that is not the stored text: `wc4.enrichment_base_problems` holds the evidence's base text to
  the checked description, its citations to the stored `description_citations` and its check record to the stored one;
  the record's `writer` is the evidence's `checker` (the models that answered), never the stored record's own.
- T and R texts, unclaimed texts and unchecked texts are not enriched (14.1); the Phase-5 card key of a W/S provenance is
  dropped when the text becomes lane E (lane WB writes the new card).
- The numbers (thin = 300 characters, 3 facts, 220-character hook, 450 characters in all, the 12-word rule against the
  existing text) are design numbers; the pilot measures them. Expect a hook yield of 35 to 55 %, not 100 %.
- Roles: the description writer is the role `enrich_writer` (high; calibration set `enrich-writer`, threshold sealed with
  the calibration), the dispute researcher runs as `field_researcher`; both answer on the model of the registry (Opus 5.6
  since D159), and the researcher's brief calls the agent by that model.
- The dispute screen's recall is measured on eleven names, ten of which it flags; it needs the categories fetched.
- The static export, Qdrant and IndexNow follow every description write; this package runs none of them.

## 15. Lane WC by role (the final repair, 2026-10-09; worktree `p2-wc`)

Owner decisions D6, D10, D22, D25 of 2026-10-08 (`output/remediation/OWNER_DECISIONS_2026-10-08.md`),
master plan X6 (`final-2026-10-08/MASTER_PLAN.md`), workstream map `plans/descriptions.md`. Claude only, and since
owner decision D159 (2026-12-21) Opus 5.6 for every role (`roles.ROLES`; no calibration is run for it, D154: 15.2 and
15.2a are the record of October 2026): the check rounds and lane WN's write round are the **fact checker's** (high),
the verification rounds `verify` and `verify2` of every run kind but lane E's are **lane WC's own web verifier's**,
`wc_web_verifier` (high, a role of its own since 2026-10-24, 15.2; lane E's verification stays the shared
`web_verifier`'s, high, `cli.verify_role`), the judge the **pilot judge's** (xhigh), the adversarial second check
**lane WC's own**, `wc_adversarial` (high, since D134 of 2026-11-07; the shared `adversarial` until then). Lane
WN's writer is the fact checker too: no writer role is registered. A MiniMax answer is never ground truth.

### 15.1 What the code does now

- **The briefs take model, role and family from the registry** (`cli._role_fields`): the printed `opus_handoff.py
  answer` command is `--answered-by <family>-check-r<round>-wc-000N --model <model> --role <role>`; `answer --role`
  refuses a model that is not the role's and records `answered_by` as `<role>:<agent>`. Agent names:
  `opus-check-r<round>-<batch>` (`sonnet-` for the adversary), `opus-wc-<batch>` for a verification batch
  (`opus-wc-verify-000N`, `opus-wc-verify2-000N`; `sonnet-wc-...` in a lane-E run), `opus-wc-judge-<batch>`,
  `opus-write-wn-000N` (the family prefix is the role's registered model, so these read `sonnet-` for answers
  given before 2026-10-24). A verifier
  must not reuse a checker's name: the batch id in the name keeps them apart and `verify-import` still refuses
  a name that checked or verified the site before. `prompts.py` and `prompts_sonnet.py` carry `{family}`,
  `{model}`, `{role}`; `CHECK_BRIEF_SONNET`, `VERIFY_BRIEF_SONNET` and `JUDGE_BRIEF_SONNET` are gone (one brief
  per stage, whatever the kind of run). The question texts are unchanged: no exported answer went stale.
- **Every brief names the shared Wikipedia cache** (`WIKI_CACHE_NOTE`; `output/remediation/final-2026-10-08/
  wiki_cache`, filled once by `final-2026-10-08/tools/wiki_cache.py`): read the site's Wikipedia text from disk
  first, fetch every other source live, one request at a time, a 403 or 429 is never a finding. A brief
  refuses to be printed while `INDEX.jsonl` is missing. The cache is a reading aid only: the import still
  fetches every quoted page itself. **The cached article is never independent confirmation** for a checker,
  verifier or judge (`WIKI_CACHE_NOTE`; `web_rules.VERIFIER_RULE`: look for a page outside the article before
  SUPPORTED on a number, date, name, superlative or present-tense state; no cap on requests), and a writer
  (`WIKI_CACHE_NOTE_WRITER`, lane WN and the enrichment) needs a page from outside it for what it must
  establish. Re-pinned 2026-10-09.
- **The importers take Claude's answers in the round's role only** (`cli._require_role`): `import`,
  `verify-import` and `judge-import` refuse an answer whose stamp is MiniMax's (the way back is `verify-void`
  below), one that names another role than the round's, and a role's answer carrying another model's stamp. Only
  an answer given before 2026-10-08 (`answered_at`, the registry's day) may name no role, and then its stamp must
  be a Claude one; **every answer given from that day on names the round's role** (`answer --role`; without it a
  Haiku answer could enter an Opus round, because the stamp is compared only with a named role). The adversarial
  check never had the exemption.
- **One agent is one agent in every role.** The independence rules compare the agent part of `answered_by`
  (`<role>:<agent>` -> `<agent>`): a verifier whose name checked or verified the site before is refused
  (`verify-import`), and a judge whose name checked or verified any site of the run is not independent
  (`judge-import`), whatever role prefix the two names carry. Fact checker, `wc_web_verifier` and the pilot judge
  are all Opus now, so the model stamp does not separate them.
- **Lane WC's roles after its calibrations of 2026-10-24** (15.2; D45, D51): `cli.verify_role` binds the
  verification rounds of every run kind but lane E's to `wc_web_verifier`, lane E's to the shared `web_verifier`
  (`enrich.VERIFIER_ROLE`); `verify-brief` prints that role and `verify-import` requires it, so a WC verification
  answered as the shared `web_verifier`, or on Sonnet, is refused. **A round exported before the move and answered
  on Sonnet (a check as `fact_checker`, a verification as `web_verifier`) is no longer importable**: the import
  names the answer and its role; the batch is answered again under the brief printed now (`verify-void` moves
  MiniMax answers only - no tool sets a Sonnet answer aside yet, so check for such rounds before the next import).
  Rounds already imported stay as they are: no build reads the role again.
- **`verify-void`** (`wc/void.py`, 15.3) - **`judge-export --sample N --seed S`** (15.4) - the adversarial second
  check (`export --adversarial`, `defect-kept-sites`, `defect-closure`, 15.5) - **`minimax-sites`** (15.6) -
  `wc/calibration.py` (15.2).

### 15.2 Calibrations (seal before the first answer; a failing role moves up one tier)

Variables as in 11.3, run from the merged main checkout. `CAL=output/remediation/calibration`;
`K="$PY scripts/remediation/wc/calibration.py"`; `CC="$PY scripts/remediation/calibrate_claude.py"`. A pool is
batches of an answered handoff whose answers are no MiniMax's (`seal` refuses one); the threshold is sealed
**before** the copy is made and the agents run. The known errors are what the pilots' judges found (Cloghanmore,
the Paris aqueduct "carved", Nyons incoherent; measured 2026-10-09): `wc/calibration.py seal` derives them from the
pilots' own `JUDGED.jsonl` and **seals them with the threshold**, before the copy is made and before any agent
answers: the kind of pool (which fixes the role and whether KEEP and KEEP_TRIMMED are one verdict), the list of
known errors, its sha256 and the known errors of sites outside the pool (`outside_pool`, named, never dropped).
`compare` takes no setting: it reads merge and expectations from the seal, `calibrate_claude.py compare` refuses a
lane pool, `calibrate_claude.py seal` refuses a `wc-...` handoff without the lane's conditions, and `verdict`
refuses a lane pool whose `COMPARISON.json` carries no `lane_failures`. A role that misses a known error fails
whatever its agreement is (`lane_failures`, counted by `verdict`). What counts as a known error, by pool:
check - a sentence the judge found WRONG may be neither KEEP nor KEEP_TRIMMED, and a site whose kept text the judge
found incoherent must not get the recorded verdict pattern again (a check answer carries no coherence flag; the
spot check of the disagreements stays the orchestrator's); verify - that sentence must be WRONG or UNSUPPORTED
(`kept-k` of the verification round the pool is, `--handoff`) and an incoherent text must be found incoherent;
judge - the WRONG sentence is found again, the incoherent text is found incoherent, at most one extra WRONG.
Measured 2026-10-09: the verify pools hold no judged-WRONG site (pilot-27c's judge found none, mass-02 was not
judged), so their list is empty and the verify bar is the agreement of 95 % plus the O18 spot check.

    # fact checker, as sealed and run on Sonnet 2026-10-24 (failed: see below; the Opus re-run is wc-fc-1o/2o/3o)
    # 6 batches, 30 sites of the three pilots; KEEP and KEEP_TRIMMED are one verdict
    $K seal --id wc-fc-1 --kind check --handoff $H/wc-pilot-2026-09-27-r1  --batches wc-0001 wc-0002 --threshold 0.9 --run $RUNS/pilot-2026-09-27     # Cloghanmore
    $K seal --id wc-fc-2 --kind check --handoff $H/wc-pilot-2026-09-27b-r1 --batches wc-0001 wc-0003 wc-0004 --threshold 0.9 --run $RUNS/pilot-2026-09-27b  # the Paris aqueduct, Nyons
    $K seal --id wc-fc-3 --kind check --handoff $H/wc-pilot-2026-09-27c-r1 --batches wc-0001 --threshold 0.9 --run $RUNS/pilot-2026-09-27c
    #   read the "lane" of each seal in $CAL/THRESHOLDS.json (the known errors, outside_pool) before the copy is made
    $K prepare --id wc-fc-N --run $RUNS/pilot-2026-09-27     # -2 with pilot-2026-09-27b, -3 with -27c
    #   one Sonnet agent per batch of $CAL/wc-fc-N, its instruction: $C brief --run-dir $CAL/wc-fc-N-run --handoff $CAL/wc-fc-N --batch-id wc-000N
    $OH validate --dir $CAL/wc-fc-N     # the calibrated batches only are answered: the other batches of the copy keep theirs
    $K compare --id wc-fc-N
    #   spot-check the URL and quote of every disagreement in COMPARISON.json (O18), count the false ones
    $CC verdict --id wc-fc-N --false-sources <n>

    # web verifier, as sealed and run on Sonnet 2026-10-24 as `web_verifier` (failed: see below; the re-run on
    # lane WC's own role is wc-wv-1o/2o): the pilot-27c verification (Opus-answered, 20 sites) and the 15 questions of mass-02
    $K seal --id wc-wv-1 --kind verify --handoff $H/wc-pilot-2026-09-27c-verify --batches verify-0001 verify-0002 verify-0003 verify-0004 --threshold 0.95 --run $RUNS/pilot-2026-09-27c
    $K seal --id wc-wv-2 --kind verify --handoff $H/wc-mass-2026-09-27-02-verify --batches verify-0003 verify-0004 verify-0005 --threshold 0.95
    $K prepare --id wc-wv-1 --run $RUNS/pilot-2026-09-27c   # and wc-wv-2 with --run $RUNS/mass-2026-09-27-02
    #   the batches are answered with $C verify-brief --run-dir $CAL/wc-wv-N-run --handoff $CAL/wc-wv-N --batch-id verify-000N
    $K compare --id wc-wv-N ; $CC verdict --id wc-wv-N --false-sources <n>

    # pilot judge (Opus, xhigh): the pilots' judge questions, the known findings recalled, at most one extra WRONG
    $K seal --id wc-pj-1 --kind judge --handoff $H/wc-pilot-2026-09-27-judge  --batches judge-0002 --threshold 0.9 --run $RUNS/pilot-2026-09-27
    $K seal --id wc-pj-2 --kind judge --handoff $H/wc-pilot-2026-09-27b-judge --batches judge-0001 judge-0004 --threshold 0.9 --run $RUNS/pilot-2026-09-27b
    $K prepare --id wc-pj-1 --run $RUNS/pilot-2026-09-27     # the judge pool is registered here (judge/ROUND.json)
    #   $C judge-brief --run-dir $CAL/wc-pj-N-run --handoff $CAL/wc-pj-N --batch-id judge-000N
    $K compare --id wc-pj-N ; $CC verdict --id wc-pj-N --false-sources <n>

`$K known --kind K --run R [--handoff H]` prints what `seal` would derive, to look at it first.

**Measured 2026-10-24** (dry run into a temporary root, `--root C:/tmp/...`, nothing sealed in `$CAL`): every `seal` and
`prepare` above runs as written - wc-fc-1/2/3 (10/15/5 cases, known errors 1/2/0), wc-wv-1/2 (20/15, none), wc-pj-1/2
(5/10, known errors 1/2) - and `brief`, `verify-brief`, `judge-brief` print for the calibration copies. Run them **with the
main checkout as the working directory**: a verify pool's round is found by its handoff path as the run recorded it
(`output/remediation/handoff/...`, resolved against the working directory), so `seal --kind verify` from a worktree
refuses with "is no verification round", and the briefs need the shared Wikipedia cache of the main checkout.

**Answered on Sonnet 2026-10-24, and what moved** (verdicts in `$CAL/verdicts/`; owner decisions D45, D51 in
`OWNER_DECISIONS_2026-10-08.md`):

| id | role (model) | agreement | verdict |
| --- | --- | --- | --- |
| wc-fc-1 | `fact_checker` (Sonnet) | 0.9216 (47/51) of 0.9 | failed: a known error kept (`5facc061.../sentence-4` KEEP); tier move to Opus |
| wc-fc-2 | `fact_checker` (Sonnet) | 0.8841 (61/69) of 0.9 | failed: below the threshold and a known error missed; tier move to Opus |
| wc-fc-3 | `fact_checker` (Sonnet) | - | sealed and prepared, never compared: its seal binds the Sonnet entry, so it can no longer be compared or closed |
| wc-wv-1 | `web_verifier` (Sonnet) | 0.8193 (68/83) of 0.95 | failed; tier move to Opus |
| wc-wv-2 | `web_verifier` (Sonnet) | 0.8986 (62/69) of 0.95 | failed; tier move to Opus |
| wc-pj-1/2 | `pilot_judge` (Opus) | 0.9565 / 0.8966 | failed, `held` (no tier above Opus); not released: the judge question is sharpened and recalibrated as wc-pj-1o/2o (X15, 15.2a) |

- **`fact_checker` moved to Opus** (D51, the D6 tier rule): it answers lane WC only - the check rounds of every run
  kind and lane WN's write round (`cli.check_role`; `test_the_fact_checker_and_lane_wcs_web_verifier_answer_lane_wc_only`
  holds every other lane's code to that), the card lane has `card_fact_checker`. The tier move of wc-fc-1 is copied
  into `roles.APPLIED_ESCALATIONS` (wc-fc-2 named the same move); the entry is `claude-opus-5-5`, high. Lane WN's
  writer moves with it: no writer role is registered.
- **Lane WC's verification got a role of its own, `wc_web_verifier`** (`claude-opus-5-5`, high, calibration set
  `wc_verify_rounds`): the shared `web_verifier` also answers identity, lane E and image identity, so D45 keeps it
  on Sonnet for them (each calibrates it on its own pools) and lane WC's context takes the move (D51). The tier moves
  of wc-wv-1 and wc-wv-2 are `roles.SETTLED_TIER_MOVES` entries, `settled_by wc_web_verifier`, decision D45 - the
  precedent is `card_adversarial`. `cli.verify_role` gives `verify` and `verify2` of every run kind but lane E's
  (plain, site-list - the defect runs and the D10 re-check -, WN) to `wc_web_verifier`, lane E's to `web_verifier`;
  `web_rules.VERIFIER_ROLES` classifies the new role.
- **The calibration tooling seals and judges the roles the lane's rounds answer in**: `KIND_ROLE` is bound to
  `cli.ROLE_CHECK`, `cli.ROLE_VERIFY`, `cli.ROLE_JUDGE` (`fact_checker`, `wc_web_verifier`, `pilot_judge`), so a seal
  binds the role's Opus entry, `verify-brief` on the copy prints `--role wc_web_verifier`, and `compare` refuses a
  fresh answer recorded as the shared `web_verifier` or stamped Sonnet. `seal` (for each `--run`) and `prepare`
  refuse a pool whose source run answers that kind of round in another role (`calibration.round_role`: an
  adversarial run's check, an enrichment run's check or verification). `calibrate_claude.py` needs no change: a
  failure is `held` now (Opus has no tier above), and `verdict` names the model the pool was answered on.

Every earlier seal of the two roles binds the entry they had (`role_sha256`), so the Opus re-run gets **new ids**,
sealed before any agent answers, on the same pools, thresholds and known errors:

    $K seal --id wc-fc-1o --kind check --handoff $H/wc-pilot-2026-09-27-r1  --batches wc-0001 wc-0002 --threshold 0.9 --run $RUNS/pilot-2026-09-27
    $K seal --id wc-fc-2o --kind check --handoff $H/wc-pilot-2026-09-27b-r1 --batches wc-0001 wc-0003 wc-0004 --threshold 0.9 --run $RUNS/pilot-2026-09-27b
    $K seal --id wc-fc-3o --kind check --handoff $H/wc-pilot-2026-09-27c-r1 --batches wc-0001 --threshold 0.9 --run $RUNS/pilot-2026-09-27c
    $K seal --id wc-wv-1o --kind verify --handoff $H/wc-pilot-2026-09-27c-verify --batches verify-0001 verify-0002 verify-0003 verify-0004 --threshold 0.95 --run $RUNS/pilot-2026-09-27c
    $K seal --id wc-wv-2o --kind verify --handoff $H/wc-mass-2026-09-27-02-verify --batches verify-0003 verify-0004 verify-0005 --threshold 0.95
    #   read the "lane" of each seal in $CAL/THRESHOLDS.json; "role"/"model" must read fact_checker / wc_web_verifier, claude-opus-5-5
    $K prepare --id wc-fc-1o --run $RUNS/pilot-2026-09-27
    $K prepare --id wc-fc-2o --run $RUNS/pilot-2026-09-27b
    $K prepare --id wc-fc-3o --run $RUNS/pilot-2026-09-27c
    $K prepare --id wc-wv-1o --run $RUNS/pilot-2026-09-27c
    $K prepare --id wc-wv-2o --run $RUNS/mass-2026-09-27-02
    #   one Opus agent per batch (a new agent, none that answered the Sonnet copies), its instruction:
    $C brief --run-dir $CAL/wc-fc-1o-run --handoff $CAL/wc-fc-1o --batch-id wc-0001          # wc-0002; wc-fc-2o: wc-0001 wc-0003 wc-0004; wc-fc-3o: wc-0001
    $C verify-brief --run-dir $CAL/wc-wv-1o-run --handoff $CAL/wc-wv-1o --batch-id verify-0001  # to verify-0004; wc-wv-2o: verify-0003 to verify-0005
    #   the briefs print `--model claude-opus-5-5 --role fact_checker` and `--model claude-opus-5-5 --role wc_web_verifier`
    for N in wc-fc-1o wc-fc-2o wc-fc-3o wc-wv-1o wc-wv-2o; do $OH validate --dir $CAL/$N; done
    for N in wc-fc-1o wc-fc-2o wc-fc-3o wc-wv-1o wc-wv-2o; do $K compare --id $N; done
    #   spot-check the URL and quote of every disagreement in each COMPARISON.json (O18), count the false ones
    $CC verdict --id wc-fc-1o --false-sources <n>     # likewise for each of the five

A miss on Opus is `held`: the owner decides (`$CC release ... --decided-by --reason --evidence`, or another pool).
**Measured 2026-10-24** (dry run, this branch's code with the main checkout as the working directory, `--root
C:/tmp/...`, nothing sealed in `$CAL`): the five seals bind `fact_checker` / `wc_web_verifier` on `claude-opus-5-5`,
high, with 10/15/5 and 20/15 cases and known errors 1/2/0 and none; the five prepares copy 10/15/5/20/15 questions;
`brief` prints "You are Opus checker wc-0001 ... --answered-by opus-check-r1-wc-0001 --model claude-opus-5-5 --role
fact_checker" and `verify-brief` "You are Opus verifier verify-0001 ... --answered-by opus-wc-verify-0001 --model
claude-opus-5-5 --role wc_web_verifier".

### 15.2a The pilot judge's question sharpened (X15, 2026-10-25; worktree `cx-wc-judge`)

**What failed.** wc-pj-1 reached 0.9565 but called the seeded WRONG sentence `5facc061.../kept-3` (Cloghanmore,
"Uniquely for a court tomb ... passage tomb-style rock art") UNSUPPORTED: it looked for support, found only
self-published pages, and did not look for the scholarly corpus that says the carvings differ from passage tomb art.
wc-pj-2 reached 0.8966 and called the seeded incoherent text `2caba95a...` (Nyons) coherent: "The ancient name"
lost its referent when K1's piece about Nyrax was cut, and the judge re-read the phrase as the town's own name. In the
gate (`cli.judge_result`, `J_THRESHOLDS` wrong 0 / unsupported share 0.05 / incoherent 0) a WRONG with a found quote
and an incoherent text are hard failures, an UNSUPPORTED only counts toward the 5 % share: the first miss turns a
failure into an allowance, the second hides one. Opus is the top tier, so the verdicts are `held`. Orchestrator
decision X15 (`final-2026-10-08/MASTER_PLAN.md`, precedent D52): no release (its reason would be false), no softer
gate - sharpen the question and recalibrate under new seals. `J_THRESHOLDS` are unchanged (a test holds them).

**What the question says now** (`wc/prompts.py` `JUDGE_QUESTION`, re-pinned in `test_wc.py`; lane WN's
`JUDGE_QUESTION_WN` is derived from it and re-pinned in `test_wn.py`, without the comparison with an old sentence a
written text does not have). It decides in three steps, in order:

1. Each kept sentence. A claim is taken as worded - tense, "still"/"today"/"now", every qualifier and hedge (D52's
   rule: a present-tense state that held only in the past is contradicted). The judge searches for what contradicts a
   claim as well as for what supports it (superlative, uniqueness and style claims named). **WRONG**: a reputable
   source contradicts a claim as worded, with that quote; the answer has no DISPUTED verdict, so a sentence that
   states as settled what reputable sources dispute is WRONG too unless it carries the sources' own hedge, and
   support from pages that are no reputable source does not outweigh a reputable contradiction (WRONG, not
   UNSUPPORTED). **UNSUPPORTED**: no reputable source states the claim either way - the verdict of a search for both
   that found neither. **SUPPORTED**: reputable sources support every claim and none contradicts it as worded.
   `web_rules.CONTRADICTION_RULE` follows verbatim, then what it means here: its DISPUTED is mapped onto this format
   ("This answer format has no DISPUTED: a claim on which reputable sources disagree, stated without the hedge they
   share, is WRONG, with the quote of the source that disputes it; stated with that hedge, it can be SUPPORTED"), so
   the rule's "never report it as a contradiction" cannot be read as a way back to UNSUPPORTED; a rounding, an
   overlapping range, an estimate or variance the claim's own hedge covers, another spelling and the same fact in
   other words stay SUPPORTED; and two sources disagree only when they state the same fact (two measures of one thing
   taken differently, or two different events, are no disagreement).
2. Each dropped sentence (DROP_OK / DROP_WRONG, unchanged).
3. Coherence, a step of its own: the kept sentences read alone, in order, beside each trimmed sentence's old wording
   and the dropped sentences. Incoherent when (a) a pronoun or definite phrase lost its referent to a drop or a cut
   piece - also when a reader could now take it to mean something still in the text; (b) a sentence now says
   something else than in the old text; (c) a sentence is no longer grammatical or ends mid-sentence; (d) the text
   contradicts itself, a kept sentence states what another denies; (e) the sentences describe two different sites.
   Coherence is decided apart from the verdicts; the closing note names which of (a)-(e) fails.

**No example from the recalibrated pools.** The first wording (commit `53a907a`) named no case, but several of its
examples were the pools' own units, and wc-pj-1o/2o re-run those pools: "passage tomb-style" and "unique" are the
seeded WRONG of `5facc061/kept-3`, "carved" where the sources say "built" is the seeded WRONG of `fedd9198/kept-3`
(both reused from `CHECK_QUESTION`), and "a route's length and a straight-line distance, an arch's span and a
bridge's length, a founding and a first mention" answered `fedd9198/kept-2` (a 26 km route against "16 km as the crow
flies", the fresh judge's UNSUPPORTED against a SUPPORTED gold - a disagreement the spec did not name), the Nyons and
aqueduct spans and Nyons' settlement against Hecataeus' mention; "the complex" also occurs in the pools. Calibrated on
those pools, such a prompt measures whether the judge follows a pointer, not whether the rules generalise. The review
of 2026-10-25 found it, and the examples were replaced by ones that match no unit of either copy: every word and
phrase the question quotes or puts in parentheses was searched in the prompts, answers and `RECORDED.json` of all
four batches of `$CAL/wc-pj-1` and `$CAL/wc-pj-2` ("moulded"/"engraved", "the tallest", "one of a kind",
"Etruscan-style", "Mycenaean in style", "the later phase", a height with or without its plinth, a ruler's accession
and his coronation: 0 hits each). One example stays although its words occur in the pools: "still", "today", "now" -
the card lane's D52 tense rule verbatim, which the spec requires; no known error of the pools is a tense error.
`test_wc.POOL_EXAMPLES` refuses the removed examples. The rules themselves remain written after the two misses (the
spec asks that they decide them), so a pass on the same pools is evidence on rules, not on unseen cases; a fresh
sealed pool the prompt has never seen would be the stronger test and is the owner's option after the verdicts.

The rules decide both misses without naming them: a uniqueness and a style attribution need a source that states
exactly that and a search for one that disputes it, and a disputed claim stated as settled is WRONG (Cloghanmore's
kept-3); a definite phrase whose referent stood in a cut piece makes the text incoherent, also when it can be re-read
as something still in the text (rule (a), Nyons' "The ancient name" beside K1's "trimmed from" line). The "same fact"
rule, now without an example, decides whether the aqueduct's 26 km route and its 16 km straight-line distance
disagree; a judge that calls it WRONG makes the one extra WRONG `MAX_EXTRA_WRONG` allows. The brief (`JUDGE_BRIEF`,
re-pinned) asks every point in the prompt's order and a search for contradiction for each kept sentence. No judge
round was open (the three pilots' rounds are imported), so no exported answer went stale.

**Open (out of X15's scope): lane E's judge question.** `JUDGE_BRIEF` is also lane E's judge brief and now asks for a
contradiction search, but lane E's question (`prompts_enrich.JUDGE_QUESTION_ENRICH`) keeps the definitions X15 found
faulty - "WRONG (a source contradicts)", "UNSUPPORTED (some claim is supported by no such source)" - and no coherence
step. A wc-pj-1o/2o pass under `pilot_judge` therefore says nothing about how the role decides lane E's question.
Before lane E's first judge round, derive its verdict definitions from the sharpened text and calibrate that question
on a lane E pool of its own (its seal binds `JUDGE_QUESTION_ENRICH` already, see below).

**The seal binds the texts** (`wc/calibration.py`). A lane WC seal records `lane.templates`: the sha256 of its
kind's question, brief and cache note (`KIND_TEMPLATES`: check - `CHECK_QUESTION`, `REASK_BLOCK`, `CHECK_BRIEF`;
verify - `VERIFY_QUESTION`, `VERIFY_BRIEF`; judge - `JUDGE_QUESTION`, `prompts_sonnet.JUDGE_QUESTION_WN`,
`prompts_enrich.JUDGE_QUESTION_ENRICH`, `JUDGE_BRIEF`; each with `WIKI_CACHE_NOTE`), as a teaser seal binds its prompt
modules. A judge seal binds the judge question of every kind of run because the seal is made before the run that is
prepared is named, and `register_judge_pool` asks the question of that run's kind (`POPULATION.json` records it), so
an edit of lane WN's or lane E's question refuses a judge seal as an edit of WC's does. `prepare` and `compare` refuse
a calibration whose texts changed after its seal ("... changed after <id> was sealed: its agents answer another
prompt"). A seal made before the binding carries no `templates` and binds `TEMPLATES_BEFORE_X15`, the texts of
2026-10-24: wc-fc-1o/2o/3o and wc-wv-1o/2o stand on unchanged texts and go on as sealed, while wc-pj-1/2 are refused -
their agents answered the old question. A judge pool's copy is **asked the question the code builds now**
(`register_judge_pool` exports the calibrated batches' questions again from the calibration run's `FINAL.jsonl` and
`SITES.jsonl`; measured 2026-10-25: the old code rebuilt all 40 questions of the two pilots' judge rounds byte for
byte, so only the template differs). Every question is built before anything is written: `prepare` builds them from
the source run before the copy exists (a site without its final text or site record refuses there and leaves the id
free), and `register_judge_pool` builds all of them again before it replaces the first. The recorded answers stay the
gold, and `compare` refuses a copy that asks another judge question and a fresh answer to another prompt (stale).
Known limits: the code that fills a question's slots (`cli.judge_prompt`, `site_block`, the kept and dropped lines) is
not bound - a change to it between seal and prepare is asked without a refusal, one after prepare is refused by
`compare`; and a check or verify pool is copied with its prompts as exported (wc-fc-1o's pool,
`wc-pilot-2026-09-27-r1`, carries the check question from before the 2026-09-27 re-pin): the binding refuses a later
edit of those texts but does not re-ask such a pool.

The re-run, new ids sealed before any agent answers, same pools, thresholds and known errors (variables of 11.3 and
15.2, main checkout as the working directory):

    $K seal --id wc-pj-1o --kind judge --handoff $H/wc-pilot-2026-09-27-judge  --batches judge-0002 --threshold 0.9 --run $RUNS/pilot-2026-09-27
    $K seal --id wc-pj-2o --kind judge --handoff $H/wc-pilot-2026-09-27b-judge --batches judge-0001 judge-0004 --threshold 0.9 --run $RUNS/pilot-2026-09-27b
    #   read "lane" in $CAL/THRESHOLDS.json: 1 and 2 expectations (5facc061/kept-3 WRONG; 2caba95a coherent False,
    #   fedd9198/kept-3 WRONG), "templates" JUDGE_QUESTION cfedf7e9..., JUDGE_QUESTION_WN 905473a0...,
    #   JUDGE_QUESTION_ENRICH 56283b5c..., JUDGE_BRIEF 22fa321b..., WIKI_CACHE_NOTE f3bcd218...; role pilot_judge, claude-opus-5-5, xhigh
    $K prepare --id wc-pj-1o --run $RUNS/pilot-2026-09-27
    $K prepare --id wc-pj-2o --run $RUNS/pilot-2026-09-27b
    grep -L "STEP 3 - coherence" $CAL/wc-pj-1o/judge-0002/judge/*.prompt.txt $CAL/wc-pj-2o/judge-000[14]/judge/*.prompt.txt   # prints nothing
    #   one fresh Opus xhigh agent per batch - none that answered wc-pj-1/2 or any lane WC batch - its instruction:
    $C judge-brief --run-dir $CAL/wc-pj-1o-run --handoff $CAL/wc-pj-1o --batch-id judge-0002
    $C judge-brief --run-dir $CAL/wc-pj-2o-run --handoff $CAL/wc-pj-2o --batch-id judge-0001
    $C judge-brief --run-dir $CAL/wc-pj-2o-run --handoff $CAL/wc-pj-2o --batch-id judge-0004
    $OH validate --dir $CAL/wc-pj-1o ; $OH validate --dir $CAL/wc-pj-2o
    $K compare --id wc-pj-1o ; $K compare --id wc-pj-2o
    #   spot-check the URL and quote of every disagreement in each COMPARISON.json (O18), count the false ones
    $CC verdict --id wc-pj-1o --false-sources <n>
    $CC verdict --id wc-pj-2o --false-sources <n>

A pass needs the agreement of 0.9 and every known error found again (`lane_failures` empty, at most one extra WRONG).
A miss is `held` again: the owner decides. The lane's judge rounds (pilots, sampled judges) wait for that verdict (D6:
a role calibrates before its first answer); no code of lane WC asks `require_passed` for the pilot judge, so the
operator holds that order.

**Lane E's writer, `enrich-writer`** (`scripts/remediation/wc/enrich_calibration.py`; `enrich.require_writer_calibration`
blocks every lane-E pilot until its verdict stands). A leave-one-out truth pool: texts lane E would enrich whose sentence
frames something about the site as open and cites a page; the writer is asked the production question about the text
without that sentence and must find the open matter again, on a quote of a host the sentence cited (units
`open_question` and `source`, comparator `enrich-recovery`). Measured 2026-10-24: 157 candidate sentences at 156 sites in
the fresh read; all 156 build; seal and prepare run (temporary root).

    EC="$PY scripts/remediation/wc/enrich_calibration.py"; R=$RUNS/enrich-cal-2026-10-24
    $C read --run-dir $R                                            # a fresh read (read-only)
    $EC candidates --run-dir $R --out $R/CANDIDATES.jsonl           # a proposal, never a decision
    #   the orchestrator reads each candidate's cited page and keeps about 40 that a source calls open:
    #   $R/CASES.jsonl, one line {"site_id", "sentence", "confirmed_by", "note"} per case
    $EC build --run-dir $R --cases $R/CASES.jsonl --out $CAL/pools/enrich-writer   # prints the seal command
    $CC seal --id enrich-writer --role enrich_writer --handoff $CAL/pools/enrich-writer/handoff \
        --batches we-0001 ... --threshold 0.7 --truth $CAL/pools/enrich-writer/TRUTH.json --comparison enrich-recovery
    $CC prepare --id enrich-writer --run $CAL/pools/enrich-writer/run
    #   one enrich_writer agent (Sonnet, high) per batch, its instruction:
    #   $C brief --run-dir $CAL/enrich-writer-run --handoff $CAL/enrich-writer --batch-id we-000N
    $OH validate --dir $CAL/enrich-writer
    $EC compare --id enrich-writer
    #   spot-check the URL and quote of every disagreement in COMPARISON.json (O18), count the false ones
    $CC verdict --id enrich-writer --false-sources <n>               # a fail moves enrich_writer to Opus (roles.py)

A calibration run's rounds are marked `calibration`: no import reads them (`verify-import`, `judge-import`
refuse). A role that fails is moved up one tier by a committed edit of `roles.ROLES`, sealed and calibrated again;
Opus has no tier above (`held`: the owner decides).

### 15.3 `verify-void`: the MiniMax verification answers of mass-03, -04 and -05

A verification round is written once, so a round holding a MiniMax answer is taken back by one tested command,
never by hand. Measured read-only on 2026-10-09 with the dry run:

| run | round 1 (`verify`) | round 2 (`verify2`) | what the void does |
| --- | --- | --- | --- |
| `mass-2026-09-27-03` | 492 of 492 MiniMax, exported, **not imported** | none | moves the 492 answers aside |
| `mass-2026-09-27-04` | 480 answers, **109 MiniMax**, imported | exported, 60 answers all MiniMax, not imported | moves the 109, `VERIFIED.jsonl.void`, takes round 2 back whole (ROUND.json, handoff `...-verify2.void-<tag>`) |
| `mass-2026-09-27-05` | 144 Sonnet, imported | 28 of 28 MiniMax, imported | voids round 2 alone: the 28 answers, `round-2/VERIFIED.jsonl.void` |

    for N in 03 04 05; do $C verify-void --run-dir $RUNS/mass-2026-09-27-$N; done          # the dry run, always first
    for N in 03 04 05; do $C verify-void --run-dir $RUNS/mass-2026-09-27-$N --apply --tag 20261009; done

Moved answers keep their layout under `<handoff>.void-<tag>/`; the stamp is read from each answer file's `model`,
never from the agent's name (the MiniMax answers are named `opus-wc-verify-...`); a Claude answer is never moved
and a later round holding one is refused; a built run is refused; a tag is used once; `<run>/verify/VOID-<tag>.json`
records every file with its sha256. Then per run, in this order (the check rounds are Opus/Sonnet and stay):

    #   mass-03: round 1 only      -> one web-verifier agent per batch of $H/wc-mass-2026-09-27-03-verify (all 99 batches)
    #   mass-04: round 1, the 109  -> the batches that lost an answer (validate names the missing labels); then verify-import
    #   mass-05: round 2, the 28   -> the batches of $H/wc-mass-2026-09-27-05-verify2
    $C verify-brief --run-dir $RUNS/mass-2026-09-27-$N --handoff $H/wc-mass-2026-09-27-$N-verify --batch-id verify-000K
    $OH validate --dir $H/wc-mass-2026-09-27-$N-verify
    $C verify-import --run-dir $RUNS/mass-2026-09-27-$N --handoff $H/wc-mass-2026-09-27-$N-verify
    #   to_verify2 > 0: $C verify-export --run-dir ... --handoff $H/wc-mass-2026-09-27-$N-verify2   (a fresh export for 04; 03 too)
    $C build --run-dir $RUNS/mass-2026-09-27-$N --first-batch 4400    # 03: 4400, 04: 4500, 05: 4600 (above every plan: > 4325)

`mass-05` needs only the 28 answers of round 2 and no re-export; `mass-04` re-imports round 1 over its 371 Sonnet
and the 109 new Claude answers; `mass-03` has no `verify2` yet. A Claude verifier must not reuse a checker's
name - the `verify-brief` names are `sonnet-wc-verify-000N` and `sonnet-wc-verify2-000N`.

### 15.4 The sampled judge

A chunk that is no pilot is judged by a seeded sample of the sites it will write, about 55 per chunk:

    $C judge-export --run-dir $RUNS/mass-2026-09-27-$N --handoff $H/wc-mass-2026-09-27-$N-judge --sample 55 --seed <S>
    #   one fresh Opus xhigh agent per judge batch: $C judge-brief ... ; $OH validate ; then
    $C judge-import --run-dir $RUNS/mass-2026-09-27-$N --handoff $H/wc-mass-2026-09-27-$N-judge

`RESULT.json` carries the draw (`sample: {sites, seed, of}`); the thresholds are the pilot's, the WN minimum does
not apply to a sample. A list run's site that is not written (`unchanged`, `defect-kept`) is not drawn. A pilot is
judged whole (`--sample` is refused for one) and a sampled result approves no plan (`pilot_approval`). A failed
sample is a finding about the chunk: **the gate refuses to write it** (`pilot_approval`: a chunk whose `judge/ROUND.json`
exists needs a `RESULT.json` that passed on exactly this plan - a judge exported and not imported, a failed one and a
plan built again after its judge all stop the write). Fix the cause (`revert4` the stamp, or clear the sentences by a
list run) and judge a rebuilt plan again, or - since 2026-11-12 - record decision O23 for the chunk and build it again
(15.4a). A chunk with no judge round at all is not asked by the gate: the sample is the operator's step.

### 15.4a Decision O23: a chunk whose sampled judge failed (2026-11-12)

Orchestrator decision O23 (`output/remediation/OWNER_DECISIONS_2026-10-08.md`, under the owner's D158): a WC write
only removes sentences, so a chunk left unwritten keeps every error the judge found live. Such a chunk is written as
what is strictly better than the live text: the judge's WRONG and UNSUPPORTED kept sentences are dropped as well (a
WRONG whether its quote was found or not, as the verdict counts it), a site the judge called incoherent is **not**
written (listed), the rest of the chunk is written. A DROP_WRONG verdict adds nothing back. The same rule holds for
mass-03, mass-04 and `defects-2026-10-02` (a list chunk has no judge; it is written on its verification as before).

    $C judge-drops --run-dir $RUNS/<run>             # dry run: what O23 would record, nothing written
    $C judge-drops --run-dir $RUNS/<run> --apply     # judge/O23.json, once (a second call is refused)
    $C build --run-dir $RUNS/<run> --first-batch $NEXT    # the plan without the judge's drops; SUMMARY.json "o23"

`judge-drops` reads the verdict as imported (`judge/RESULT.json`, `judge/JUDGED.jsonl`) over the plan the judge
judged, and refuses: a pilot (judged whole), a judge that passed, a verdict with a dependent judge (repair it,
section 10 of the playbook), and a plan built again after the judge (the judge's K numbers belong to the judged plan).
`O23.json` records the decision's text, the sha256 of `RESULT.json` and of the judged plan, and per judged site the
judge, its model stamp, the sha256 of the text it was shown and the sentence numbers it dropped (`judge-wrong`,
`judge-unsupported`), and the sites left out. From then on `judge-import` is refused for the run.

The rebuilt plan carries the decision in the evidence of **every** row of the run (`evidence.judge`: decision, the
sha256 of `O23.json`, judge, judged text sha256 and drops; a site outside the sample names the decision with no
judge and no drop). A text the drops shortened names them in its public check record (`_description_check.judged`:
`{decision, dropped}`); its `verified_sha256` stays the sha256 of the text the verifier confirmed, which is then not
the served text, and the drops say why. The judge's model joins the disclosure of such a text. A text whose kept
sentences the drops took whole is cleared (WN's population). The pronoun rule runs after the drops.

The gate (`pilot_approval`) writes a chunk whose sampled judge failed only when `O23.json` still names the verdict
as imported and the plan was built on it: every outcome names the recorded decision and exactly its site's drops,
and no left-out site is planned; `write_gate4.py` prints `sampled judge failed, written on decision O23: <run>`.
Every other gate stands: a chunk without the record, and every other run, still needs a passed judge on exactly its
plan. `wc4.verification_problems` re-derives the drops from the evidence (the judge was shown the verified text,
the final decisions are the verified ones less the drops), `wc4.wc_problems` accepts a served text that is not the
verified one only beside a `judged` record, and the transaction's invariant 5 exempts `verified_sha256` only where
the check record's `judged` and the plan row's `evidence.judge` both name O23. Unsampled sites can still carry a wrong
sentence the chain missed: the final report gives the judge's measured rate per chunk, not a claim that they are clean.

**Since 2026-12-22 lane E takes O23 too** (a chunk of `export --enrich`; a pilot stays judged whole). An open question
the judge calls INVENTED goes as `judge-unsupported`; the enrichment record names the drops (`judged`, as the check
record does) and invariant 5 holds it the same way. A dispute text that loses one of its two positions to the judge is not
written (`dispute-one-position`), and `wc4.dispute_problems` asks it again in the writer (`write4._enriched_problems`) and
in the acceptance (D21).
A text of lane W or S under decision O33 loses only what the judge called WRONG on a quote code found (11.4). And a text
whose check record names a judge's drops is a checked text: until then lane E refused the 50 of them as
`unchecked-text`, because its verified text is not the served one (`enrich.classify`).

### 15.5 The defect sites (D25b): 160 on 2026-10-24

The population is built by `defect-population` against a fresh read: every DESCRIPTION_DEFECTS line whose site still
serves the text the line was found on, the sites an earlier repair run asks (`--asked`), and the sites whose lines are
lost (`--lost`). **The 9 lines of `wb-cardgap-2026-10-07` are lost** with the removed worktree `db-finish` and are not
rebuilt: the journal of the run's card steps carries no description defect, and the AUDIT_LOG names the claims in prose
only, so a rebuilt line would invent its URL and quote. The record
`output/remediation/final-2026-10-08/reconstructed/wb-cardgap-2026-10-07.DESCRIPTION_DEFECTS.lost.json` names the five sites
(Wamanmarka, Chumbivilcas; Tanqa Tanqa; Lakhan-Jo-Daro; Wain's Hill; Cave of Niaux) and why; the card lane finds them
again (a re-card's verify writes new lines), and the population counts them as `lost` until then.

A site an earlier run asks is `asked` only while that run's frozen prompt carried every standing claim of it (the
entry's `defects`, compared by sentence text and claim: the URL and quote are evidence). A claim a later pilot found
that the prompt did not carry makes it `asked+new-claims`: it goes on the new list with **every** standing claim,
because the new run's plan is the later one and takes the site over in the gate (`asked-again-later`), so its agent
must see the earlier claims too. Measured 2026-10-24 (read `6136de87`): 197 lines in 10 files, 0 skipped,
**population 160 = 134 asked by defects-2026-10-02 + 2 asked+new-claims + 19 new** (the three shorts pilots: 5, 8, 8
sites) **+ 5 lost**; the list holds 21 sites. The two are Hatun Uchku (`7a1fc276`, "2,206 metres") and Larisa, Argos
(`e7f9d07d`): `wb-shorts-pilot2-2026-10-19` found the claim of `wb-ws-2026-09-27-0x` again in other words.

    # 1. the continuation of defects-2026-10-02 (136 sites, 45 answered by Sonnet, 91 held): its frozen prompts are
    #    answered now by the fact checker (brief, validate, import, verify, build --first-batch 4700), exactly as 11.3.
    #    Its 19 sites whose raw_data lane WB moved since the read (_card_provenance only, measured) are NOT read again:
    #    the gate plans them over the live raw_data (15.10). Its 2 asked+new-claims sites are taken over by step 2.
    # 2. the new sites: a run after it
    R=defects-2026-10-24
    $C read --run-dir $RUNS/$R
    DEF=$(for f in $M/teaser/runs/*/DESCRIPTION_DEFECTS.jsonl; do printf -- '--defects %s ' "$f"; done)   # all 10 files
    $C defect-population --run-dir $RUNS/$R $DEF --asked $RUNS/defects-2026-10-02 \
        --lost $M/final-2026-10-08/reconstructed/wb-cardgap-2026-10-07.DESCRIPTION_DEFECTS.lost.json \
        --out $RUNS/$R/DEFECT_SITES.txt
    #   DEFECT_SITES.txt: the new and the asked+new-claims sites; .report.json their claims; .population.json all
    #   160 with their state (and new_claims per asked site)
    $C export --run-dir $RUNS/$R --handoff $H/wc-$R-r1 --sites $RUNS/$R/DEFECT_SITES.txt \
        --defects $RUNS/$R/DEFECT_SITES.txt.report.json
    #   ...answer, import, verify, build --first-batch 4710, write in the chain (15.8)

A text whose check keeps every sentence is `defect-kept` and not written; that is the adversarial check's list.
After the repair plans are **written and accepted**:

    A=defects-adv-2026-10-09
    $C read --run-dir $RUNS/$A                                     # a fresh read: the written texts are in it
    $C defect-kept-sites --run-dir $RUNS/$A --from $RUNS/defects-2026-10-02 --from $RUNS/defects-2026-10-24 --out $RUNS/$A/KEPT.txt
    #   each standing claim is found again in the live text and numbered as it stands (a trimmed sentence by its
    #   final text); `skipped` counts text-changed-since / no-description / retired / not-a-curated-row
    $C export --run-dir $RUNS/$A --handoff $H/wc-$A-r1 --sites $RUNS/$A/KEPT.txt \
        --defects $RUNS/$A/KEPT.txt.report.json --adversarial      # no --after, no --pilot
    #   Opus, high, role adversarial, one agent per batch: $C brief ... ; $OH validate ; $C import ; the verify
    #   rounds are the web verifier's as everywhere ; $C build --run-dir $RUNS/$A --first-batch <next>
    $C defect-closure --run-dir $RUNS/$A                           # CLOSURE.json and the lines for AUDIT_LOG.md

The adversary is told the claim, the sentence and the page that contradicts it and to look for the strongest
evidence **against** the sentence first (`ADVERSARIAL_OPENING`); a DROP is written like every WC drop (follow the
plan through the gate), a KEEP closes the defect line: `defect-closure` prints the claims the adversary refuted
with its note, its machine-checked quotes and the verifier's verdict - append them to `AUDIT_LOG.md`. Tebessa
(304 or 305) gets its sourced decision in this check. A repair only drops; a corrected sentence is lane E's.
Every repaired site's WB card turns stale (the `desc_sha256` tie): `lane WB select` finds them.

### 15.6 The Claude re-check of MiniMax-touched texts (D10)

    R=wc-recheck-minimax-2026-10-09
    $C read --run-dir $RUNS/$R
    $C minimax-sites --run-dir $RUNS/$R --from $RUNS/mass-2026-09-27-01 --from $RUNS/mass-2026-09-27-02 \
        --closed $M/final-2026-10-08/reconstructed/p4wc-4325.closed.json \
        --out $RUNS/$R/MINIMAX_SITES.txt
    #   run it in the main checkout: a --closed record is read only while it holds against lane WC's apply root
    #   (--apply-root names another), as the gate reads it; the report's closed[].holds_against says where

Each source run is read against the checkout it lives in (`<tree>/output/remediation/wc_runner/runs/<name>`
records its handoffs relative to that tree), and a round whose handoff is not there stops the command. **The WN pilot
`wn-2026-10-06` is lost** (its run and handoffs lived in the removed worktree `db-finish`): its 17 texts are named from the
record of its closed batch (`--closed`, 15.10) - all 17 MiniMax-shaped (the journal's `checker` is `model4.AI_SYSTEM`) -
under the same rule as a source run's: the live text still the one `wn-2026-10-06` wrote. The record is read strictly
(`closed_wc_batches.read_record`) and only while `verify` finds nothing - the batch files, the journal rows, the
acceptance, and a site list whose `minimax` flags are its journal rows' checkers - so an edited or stale record stops
the command instead of shortening the list. A site is on the list when an answer stamped MiniMax stands in a check, write or verification round of a source run
(the judge only measured) **and** the live text is still the one that run wrote (`_description_check` names the run
and hashes the text). Measured on the owner's side before: 63 verify2 answers of mass-02 (57 sites still hold their
text, 5 cleared, 1 without a record) and the 17 WN texts; the report names the others by reason (`cleared`: lane
WN's rerun takes them; `rewritten-since`; `retired`). Then a site-list run, no `--defects`:

    $C export --run-dir $RUNS/$R --handoff $H/$R-r1 --sites $RUNS/$R/MINIMAX_SITES.txt   # a WN text is asked as `web`
    #   fact checker (Opus) check, wc_web_verifier (Opus) verify, build, a sampled Opus judge (15.4), write in the chain

### 15.7 The WN rerun (D22)

The 28 empty sites, the sites a WC check cleared (a cleared site holds no WC key) and the five mass-02 clears are
lane WN's population by themselves: `export --wn` asks every curated site without a description. The site block
names the English Wikipedia title and the Wikidata item (`site_block`), the agent finds the article in the shared
cache first. Sites of the old WN pilot that stayed empty (Kyaneai Tarihi Sarnic, Templo del Sol, Te Pito Kura) are
asked again: do **not** pass `--after` the old WN run. Leave out what D13/D14/D20 take (modern-town records,
duplicate pairs, retired sites) with `--exclude F`, and run it **after** the WC clears are written:

    R=wn-2026-10-09
    $C read --run-dir $RUNS/$R
    $C export --run-dir $RUNS/$R --handoff $H/wn-$R-w --wn --pilot 20 --seed <S> [--exclude F]
    #   writer Opus (fact_checker), new Opus verifiers (wc_web_verifier), an Opus xhigh judge of the pilot (judge-export, whole);
    #   J_THRESHOLDS unchanged: 0 WRONG, <= 5 % UNSUPPORTED, 0 incoherent, >= 10 of 20 judged
    $C export --run-dir $RUNS/wn-2026-10-09b --handoff $H/wn-...-w --wn --after $RUNS/$R           # the rest, one chunk

The new pilot is the **first WN plan** the gate names (`pilot_approval`: the first plan of each kind is a judged pilot's):
the old pilot's plan is lost and its batch `p4wc-4325` is closed by record (15.10), and it was MiniMax-judged, so it
approves nothing any more. The gate's API check (12.6) still applies. Sites that stay empty are final: no card, no Short.

### 15.8 The chain the gate names

`PLANS` in run order, the plain WC pilot first: `pilot-2026-09-27c`, `mass-2026-09-27-01`, `-02`, then `mass-03`,
`-04`, `-05`, `defects-2026-10-02`, `defects-2026-10-24`, the MiniMax recheck run, the new WN pilot and its chunk, the
adversarial run last. The old WN pilot is **not** named: its batch `p4wc-4325` is closed by record and the gate says so
("closed batch p4wc-4325: written and accepted, its WC plan lost ..."). Measured 2026-10-24 (dry run, read-only): the
first three plans re-plan to the 2,001 rows they wrote, 11 `written-by-p4`, 0 open batches, `WRITE_EXIT=0`. Dry, `--rehearse`, `--apply --step
100`, acceptance with `--allow-stamp wb-teaser-prov-%`, `--accept`, finally `--complete`; run the acceptance from
a tree that has `model4.AI_SYSTEMS` with the Claude-only strings (otherwise 209 false deviations); write the
acceptance log as UTF-8 without BOM (Git Bash `>` is fine, PowerShell 5.1 `1>` is UTF-16).

### 15.9 Mutation cases and measurements

`WCR_MUTATIONS` in `scripts/remediation/phase3/mutation_sweep.py` (`mutation_sweep.py "wc roles" "wc adversarial"
"wc sample" "wc minimax" "wc void" "wc calibration"`) holds a case for every guard above; the tests are
`tests/remediation/test_wc_roles.py`, `test_wc_void.py`, `test_wc_repairs.py`, `test_wc_calibration.py`, and the
re-pinned briefs in `test_wc.py` and `test_wn.py`. The guards of 2026-10-24 (15.10, 15.5, 15.6, 15.2 and the Phase-4
disclosure, X10) are `mutation_sweep.py "wc write4" "wc gate" "closed batches" "wc minimax" "wc defects population"
"enrich calibration" "p4 disclosure"`, over `tests/remediation/test_phase4_wc_write.py`, `test_wc_list.py`,
`test_closed_wc_batches.py`, `test_wc_desc_population.py`, `test_enrich_calibration.py` and `test_phase4_review.py`.
The role moves after the WC calibrations (15.2: `fact_checker` to Opus, `wc_web_verifier`, `verify_role`, the
pool's round role) are thirteen more cases in the same families, `mutation_sweep.py "wc roles" "wc calibration"`,
over `test_roles.py`, `test_wc_roles.py` and `test_wc_calibration.py`; the registry's own guards stay
`mutation_sweep.py "claude roles"`, `mechanical/mutation_sweep.py "wd5-adv" "d36:"` and
`teaser/mutation_sweep.py "teaser card-adversarial"`.
X15 (15.2a) adds eighteen cases: eight in `"wc calibration"` (the seal records the texts; prepare and compare refuse
a changed text; a seal without texts binds `TEMPLATES_BEFORE_X15`; the judge pool is asked the current question; a
copy asking another question and a stale fresh answer are refused; over `test_wc_calibration.py`) and ten in
`"wc judge question"` (the contradiction rule, the UNSUPPORTED definition, the DISPUTED-as-fact rule, the tense
rule, the coherence step and its (a), (d) and (e), the brief's search for contradiction, over `test_wc.py`; lane
WN's derived question, over `test_wn.py`). Every earlier anchor of the `"wc "` families still matches.
The review of X15 adds nine: four in `"wc judge question"` (a pool example put back in the made-of and in the
disagreement example, over `test_the_judge_question_points_at_no_unit_of_the_recalibrated_pools`; the DISPUTED
mapping left out; two measures of a thing counted as a disagreement) and five in `"wc calibration"` (lane WN's or
lane E's judge question not bound; a bound text read from the wrong module; prepare building no question before the
copy; an unbuildable question passing). The test that `register_judge_pool` builds every question before it
replaces the first (`test_the_copy_is_asked_its_new_questions_only_once_all_are_built`) has no single-anchor mutant:
the build and the swap are two calls apart.
Decision O23 (15.4a) adds sixteen cases, `mutation_sweep.py "o23"` (the record, the gate's plan check, the left-out
sites, the decision's refusals, the drops in `wc4`, invariant 5's exemption), over `test_wc_roles.py` and the pinned
statement in `test_phase4_wc_write.py`; the four anchors it moved (`"wc roles: a failed sampled judge"`, `"verify
reason of a check decision"`, `"served text need not be the verified"`, `"invariant 5 skips the verified"`) match again.

### 15.10 Closed batches and stale reads (2026-10-24)

**A batch whose WC plan is lost.** Apply batch `p4wc-4325` - the 17 texts of the WN pilot `wn-2026-10-06`, written
2026-10-06 and accepted as step 12 - lost its plan, `POPULATION.json` and `judge/RESULT.json` with the worktree
`.claude/worktrees/db-finish` (removed between 2026-10-09 and 2026-10-17; no copy anywhere, scout of 2026-10-24), and the
gate refused every WC plan while the batch could not be named. It is closed by a versioned record, reconstructed from the
production journal (read-only) and checked against the batch's surviving `PLAN.jsonl`, `APPLIED.json` and acceptance:

    T="$PY output/remediation/tools/closed_wc_batches.py"
    $T reconstruct --batch p4wc-4325 --lost-run wn-2026-10-06 --lost-where <where it lived> --lost-file WC4.jsonl \
        --lost-file POPULATION.json --lost-file judge/RESULT.json --by "<who>" --reason "<why>"   # done once, 2026-10-24
    $T verify                                     # every record against the apply root: CLOSED_EXIT=0

The record is `output/remediation/final-2026-10-08/reconstructed/p4wc-4325.closed.json` (34 rows at 17 sites, the
journal rows' change keys and the sha256 of their values and evidence, the batch files' sha256, the acceptance it was
accepted on, the lost files, who and why). The gate (`write_gate4.wc_batches`, `--closed-batches` names another record
directory) accepts the batch in the apply root only while the record holds, never plans it again and keeps its
`PLAN.jsonl` in the lane plan, so every acceptance still judges its rows against the journal; a batch neither named nor
closed is refused as before. Its 17 texts go to the D10 re-check (15.6).

**The closed batch is a link of the chain.** All 17 sites were cleared earlier by named batches (the pilot `p4wc-4003`
and mass-02), which re-plan those clears; the D10 re-check then plans the WN text again. The one-site-one-batch check
(`write4.wc_sites_planned_twice`) accepts two batches on one cell only when their rows chain, and without the closed
batch's rows the clear's NULL never meets the re-check's old value (the WN text): the gate would stop the whole lane
again. `write_gate4.wc_chain` therefore puts each closed batch's recorded `PLAN.jsonl` rows (verified through its
record, never rendered) into that check at the place they were written: before the first named plan not accepted on an
earlier step (not written, pending, or accepted later). A raw_data link chains on the description's own state
(`write4._links`, `description_part` without the card sub-key), because 2 of the 17 carry lane WB's `_card_provenance`
since; the transaction still holds the full old value. Measured 2026-10-24 (read-only, a copy of the apply root): the
real chain plus a re-check of the 17 texts at production's live values gives 17 sites planned twice without the
closed batch and 0 with it.

**Stale reads.** The gate compared the whole description and raw_data pair a site was checked with, so a write of
another lane to `raw_data` voided a built plan as `moved-since-check` (19 of the 136 sites of `defects-2026-10-02`, by
lane WB's `_card_provenance`; the field lane's provenance markers would do the same). It now holds the description and
the description's own state (`write4.description_part`: WC's keys, the provenance's Phase-5 card left out unless the
write keeps one - WB sets it to null); another lane's key is kept and the row is planned over the live raw_data, its
old value exactly what the gate read and the transaction holds (guard 4). A write that lands between the gate's read
and the transaction stops the batch at the preflight (`STOPPED.json`, nothing written, nothing lost): read it, run the
gate again (a fresh live read), and do not run a raw_data lane over the same sites while a WC step is being applied. A
written batch re-plans from what it wrote (`wc_bases`), so a later stamp never changes its rows.
