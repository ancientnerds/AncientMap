# Playbook: lane ids - missing and wrong links, parents, foreign names

Written 2026-12-21, revised 2026-12-22 after its review, for the campaign of `GOAL_2026-12-21.md`. Parts 2 to 5 run in this order: the links first,
because the parents and the names are judged against a site's item and article. For the parents and the
names, the playbook of 2026-11-10
(`output/remediation/final-2026-10-08/drivers/d23-names-d25-parents/PLAYBOOK.md`, "OLD PB") stays the
reference for refusal texts and exit codes; where the two differ, this one counts. Every role answers on
`claude-opus-5-6` (D159) and none needs a calibration (D154).

Measured read-only on 2026-12-21 (fresh export into a scratch folder, 4,866 visible sites):

| part | population |
|---|---|
| ids | 387 sites: 359 without a Wikidata item, 22 with links D14 found wrong, 20 generic titles ("Theatre", "Taula"), overlaps counted once; plus the sites whose article or item the site review flags |
| parents | 351 pairs, 171 parents, 330 children: 182 pairs by name, 226 by the Wikidata harvest, 169 only by Wikidata |
| names | 716 with a defect, 433 of them only a comma qualifier (not asked), 283 hard; 72 of the hard ones already are an English form (not asked), so 211; plus what the site review flags |

## 0. Shell and rules

```bash
cd /c/PythonProjects/AncientMap            # the main checkout, after build/2026-12-21-ids is merged
export PYTHONIOENCODING=utf-8
PY=./.venv/Scripts/python.exe
I=scripts/remediation/identity
OH=scripts/remediation/opus_handoff.py
RUN=output/remediation/final-2026-10-08/identity      # the shared discovery directory of all identity lanes
D=output/remediation/final-2026-12-21/drivers/ids
H=output/remediation/handoff
REVIEW=output/remediation/final-2026-12-21/review     # the site review's run directory
SLOT="$PY scripts/remediation/write_slot.py --owner ids --wait 3600"   # builder `write`: one write at a time
W=$(date -u +%F)                                      # a wave label; a second wave of the day is ${W}b
mkdir -p $D/briefs $D/logs
```

- One production writer at a time, always behind `$SLOT --`; none from 02:10 to 04:45 UTC; today's restore
  drill must be good (the slot checks both and names the drill command). Without the merged `write_slot.py`
  no write starts.
- Wikimedia: `candidates`, `funnel.py --fetch` and every `import` read Wikidata and Wikipedia, one request at
  a time. Only one of them runs at once over all lanes, and none beside the bulk download.
- At most 12 web agents over all lanes (one shared queue, `web_queue.py`). One fresh agent per batch, its brief is its whole prompt.
- Never repair a `REFUSED: ...` by editing or deleting a record. Never re-run an `apply` whose outcome is
  unknown (exit 4, 5, 6): read the journal for the stamp.
- Do not `git add` a `PLAN.jsonl` (it trips gitleaks).
- Stop and report when a spot check (section 6) finds two or more wrong rows of ten.

## 1. The findings of the site review, and a fresh export

`findings` belongs to builder `review`. The two files carry when each site was reviewed and, for an identity,
which part is wrong; every command below reads them, so give them the same names for the whole campaign. After
a later review round make them again, then `export.py`, then section 1b.

```bash
$PY scripts/remediation/site_review/run.py findings --run $REVIEW --aspect identity --out $D/identity.jsonl
$PY scripts/remediation/site_review/run.py findings --run $REVIEW --aspect name --out $D/names.jsonl
$PY $I/export.py                                      # one read-only production read -> $RUN/EXPORT.jsonl
```

The ids lane takes only the identity findings about the part `article` or `item`. One about the description,
the card or the picture is that lane's to close, and does not make the identity open here.

Never run `export.py`, `funnel.py`, `names_triage.py`, `parents.py` or `dup_judge.py decisions` while a parent
or name round is exported and not imported, or between a name `result` and its last `plan`: both read those
files again. The rounds of the ids lane keep their own contexts and do not mind.
A site with a finding that is not visible any more is refused by name: take its line out of the file.

**Lane D13 goes first** on a site both lanes ask: it decides which place the record designates, and only then
do the links have a right answer. After the review (2026-12-22) the population is 922 sites: 509 wait for D13, 413
can be asked at once; a flagged site that is not in D13's funnel is among the 413. So D13 makes the shared discovery (its playbook, section 1:
`export.py`, then `funnel.py --fetch --extra`) before the first `export` here, and every `export` of this lane
carries `--exclude-retarget`: it leaves out each site of D13's funnel until D13 has said KEEP, or has written its
links, name and point (`point_type` recorded with `chain-done`). While D13 runs, nobody makes the discovery
again. After its last wave run `export.py`, `candidates` and the same `export` again: it asks the sites that are
free now. Sites D13 rejects, holds or leaves waiting stay out and stay in `OPEN_IDENTITY.txt`; once the
orchestrator has settled them, ask them with `--sites-file FILE` instead of `--exclude-retarget`. `--hold FILE`
(ids, one per line, may be repeated) leaves out the sites of any other lane that has to write first.

**1b. A site asked again.** `result` counts the sites whose answer cannot stand or cannot be written any more as
`ask_again`:

- the review flagged it after its last answer;
- a wave skipped it as `changed-since-the-question`: another lane wrote its name, links or source after the
  answers. It is asked again even when production holds the agreed links by now, because its answers judged another
  record; the new ones then close it, or go into a new wave;
- it is `unplaced`, `disputed` or `duplicate`, and its name, links or point are others in the export now.

They are asked in a moved round, on an export read after the review or the skip (else `REFUSED: ... run export.py`):

```bash
$PY $I/run.py --lane ids candidates --findings $D/identity.jsonl
$PY $I/run.py --lane ids export-moved --stage ids-web --handoff $H/ids-web-r3 --findings $D/identity.jsonl
#   brief, answer, validate, import as in 2.2, then the later stages, each only if it has something to ask:
$PY $I/run.py --lane ids export-moved --stage ids-confirm --handoff $H/ids-confirm-r3
$PY $I/run.py --lane ids export-moved --stage ids-settle --handoff $H/ids-settle-r3
```

A moved round holds the sites asked before; a plain `export` holds those never asked, so run both for a stage
that has both. The names lane does the same (`$HOLD` as in section 5):

```bash
$PY $I/names_triage.py --findings $D/names.jsonl
$PY $I/run.py --lane names export-moved --stage name-clean-web --handoff $H/d23-name-clean-web-r3 --findings $D/names.jsonl $HOLD
$PY $I/run.py --lane names export-moved --stage name-clean-recheck --handoff $H/d23-name-clean-recheck-r3 --findings $D/names.jsonl $HOLD
```

A moved round of the ids asks a site also when it has an item by now and no plain `export` would hold it. The round
number in a directory name is only a label; the import takes the round `export-moved` prints.

## 2. ids: the item and the article

**2.1 Leads** (Wikimedia, about four requests a site at one a second, half an hour for 387; resumable: run it
again after an interruption; a site whose name or point changed since is read again). They stand in the
question and are never an answer.

```bash
$PY $I/run.py --lane ids candidates --findings $D/identity.jsonl
```

**2.2 First answer.** 5 sites per batch, about 78 batches; use `--pilot 25` for the first round.

```bash
$PY $I/run.py --lane ids export --stage ids-web --handoff $H/ids-web-r1 --findings $D/identity.jsonl --exclude-retarget --pilot 25
$PY $I/run.py --lane ids brief --stage ids-web --round r1 --batch-id r1-b01 > $D/briefs/ids-web-r1-b01.txt
$PY $OH validate --dir $H/ids-web-r1                  # "missing" names what is still open
$PY $I/run.py --lane ids import --stage ids-web --round r1
$PY $I/run.py --lane ids status --stage ids-web
$PY $I/run.py --lane ids export-reask --stage ids-web --handoff $H/ids-web-r2   # held answers, at most twice
```

After the pilot, the same `export` without `--pilot` and with a new handoff directory asks the rest. The
verdicts:

| verdict | says | written |
|---|---|---|
| `ITEM` | this item (and article) is about exactly this site and lies within 1 km of the point | yes |
| `UNPLACED` | the item is about exactly this site, but has no coordinates or lies over 1 km away | never; stays open |
| `NONE` | no item is about this site | removes the links the record carries |

An answer that gives up the record's current item or article says in `stored_about` what that link is about and
quotes its page; without that it is refused in shape, so nothing is deleted unread. For a current article URL that
only redirects to the article given it says `redirect to <Title>`; an `UNPLACED` gives nothing up. An answer is held when a
quote is not on its page, an `ITEM` is not at the place or an `UNPLACED` is, the title is a redirect or another
item's article, or the item has an English article the answer left out.

**2.3 Second answer.** The same question for every decided site, `NONE` too, by the role `adversarial`. The
prompt does not say that there is a first answer; the agent must not be told and must not be one that answered
2.2.

```bash
$PY $I/run.py --lane ids export --stage ids-confirm --handoff $H/ids-confirm-r1 --exclude-retarget
$PY $I/run.py --lane ids brief --stage ids-confirm --round r1 --batch-id r1-b01 > $D/briefs/ids-confirm-r1-b01.txt
$PY $OH validate --dir $H/ids-confirm-r1
$PY $I/run.py --lane ids import --stage ids-confirm --round r1
$PY $I/run.py --lane ids export-reask --stage ids-confirm --handoff $H/ids-confirm-r2
```

**2.4 Third answer**, only where the two differ. It is the same question again: neither the prompt nor the agent
is told of the two answers. Two of three decide, and the journal names the reader who said otherwise.

```bash
$PY $I/run.py --lane ids export --stage ids-settle --handoff $H/ids-settle-r1 --exclude-retarget
$PY $I/run.py --lane ids brief --stage ids-settle --round r1 --batch-id r1-b01 > $D/briefs/ids-settle-r1-b01.txt
$PY $OH validate --dir $H/ids-settle-r1
$PY $I/run.py --lane ids import --stage ids-settle --round r1
```

`REFUSED: no question to ask` in 2.4 means that no two answers differ.

**2.5 Result.** Run it after every import and after every wave, always with the same `--findings`.

```bash
$PY $I/run.py --lane ids result --findings $D/identity.jsonl
```

It writes into `$RUN/ids/`:

- `RESULT.jsonl`: where every asked site stands (`item`, `none`, `unplaced`, `duplicate`,
  `disputed`, `held`, `waiting`), with both answers' reasons and quotes, and `sources_named`: the pages about
  the site the readers named;
- `DUPLICATES.jsonl`: the item found is another visible record's, or two asked sites were given the same one.
  Not written; the pair goes to D14 (one site under two records, or the other record's item is wrong). Once
  D14 has merged the pair or freed the item, `export.py` and `result` make the site `item`, and the next
  `wave` takes it. When D14 finds two places and no stored link is there to free (both sites only have an answer),
  let the site review read the two again (`site_review/run.py export --sites FILE`, a new round). The one it flags is
  asked again (1b), and the other goes on once the new answers name another item or none;
- `UNPLACED.jsonl`: the item is known and cannot be placed. `record_carries_it` says whether the record has it
  already. Over 1 km: the point or the item's coordinates are wrong, which is the location lane's; once the
  point has moved, a new export makes it `ask_again` (1b). Without coordinates: the orchestrator decides on the
  quotes and closes the finding by hand;
- `OPEN_IDENTITY.txt`: the sites whose identity is not settled in production. This is the `--hold` of the
  names, and the list the picture lane takes as open identities;
- `CLOSING.jsonl`: for the goal status, section 7: only the sites with a finding, each dated by its write or by
  its last answer;
- `WAVE_SKIPS.jsonl`: what a wave did not write, and why.

**2.6 The write**, at most 100 sites a wave. An answer inserts a missing row, replaces a wrong one or removes
one nothing replaces. `source_url` changes only when it is an English Wikipedia article other than the one
found: to that article, to the page both readers named, or to empty. A page only one of them named is not
written; it stands in `sources_named` for the fields lane.

```bash
$PY $I/run.py --lane ids wave --wave $W
$PY $I/run.py --lane ids plan-links --wave $W
$PY $I/run.py --lane ids step check --wave $W
$PY $I/run.py --lane ids step rehearse --wave $W
$PY $I/run.py --lane ids step probe-guards --wave $W
$SLOT --stamp "${W}_ids-links-001" -- $PY $I/run.py --lane ids step apply --wave $W
$PY $I/run.py --lane ids step verify --wave $W
$PY $I/run.py --lane ids step rehearse-rollback --wave $W
$PY $I/run.py --lane ids verify --wave $W             # records the landed sites; exit 0 = 0 deviations
$PY $I/run.py --lane ids result --findings $D/identity.jsonl
```

One command per call, and stop at the first exit code that is not 0. `rehearse`, `probe-guards` and
`rehearse-rollback` open a transaction on production and roll it back: keep them out of the night window and
away from another lane's write (put `$SLOT --` in front of them too when another lane writes). The step
directory is `output/remediation/qid_repair/ids/<W>/step-001`. A wave is planned once: a second `plan-links` is
`REFUSED: ... a wave is planned once` with nothing written. After a restart do not plan again; run `step verify`:
exit 0 says the write has landed (go on with `rehearse-rollback` and `verify`), else go on at `step check`.
`verify` may be run again at any time; it reads the wave's own plan and the journal.
Every skipped site stays in `OPEN_IDENTITY.txt`. One skipped as `item-carried-by-another-site` or
`item-planned-for-another-site` is D14's, and a later `wave` takes it once production shows no other carrier.
One asked again since (1b) is open for a new wave too. One skipped as `changed-since-the-question` is
asked again (1b): make a new export after the skip, then the moved rounds, `result`, and a new `wave`.

**2.7 The other names of the new items**, once after the last wave (Wikidata; report first, then `--apply`):

```bash
ssh ancientnerds "docker exec ancient_nerds_api python -m pipeline.wikidata_name_backfill"
$SLOT --stamp wikidata-name-backfill -- ssh ancientnerds "docker exec ancient_nerds_api python -m pipeline.wikidata_name_backfill --apply"
```

It only adds rows. The other-language names an earlier backfill wrote for an item that was wrong stay in
`unified_site_names`: no lane removes them. List the sites with a replaced or removed item for the
orchestrator.

## 3. Fresh discovery for the parents and the names

After the last ids wave has landed:

```bash
$PY $I/export.py
$PY $I/funnel.py --fetch                              # the new items join the local harvest (Wikidata)
$PY $I/names_triage.py --findings $D/names.jsonl
$PY $I/parents.py
```

`parents.py` prints `items_not_harvested`: it must be 0 (else `funnel.py --fetch` did not finish).

## 4. Parents (D25)

The questions name for each pair whether the name or Wikidata suggests it; the rules of the verdict are
unchanged. 5 parents per batch, about 35 batches, then the recheck of every `PART`.

```bash
$PY $I/parent_judge.py export --stage parent-verdict --handoff $H/d25-parent-verdict-r1
$PY $I/parent_judge.py brief --stage parent-verdict --round r1 --batch-id r1-b01 > $D/briefs/parent-verdict-r1-b01.txt
$PY $OH validate --dir $H/d25-parent-verdict-r1
$PY $I/parent_judge.py import --stage parent-verdict --round r1
$PY $I/parent_judge.py export --stage parent-verdict --handoff $H/d25-parent-verdict-r2   # held ones, at most 3 rounds
$PY $I/parent_judge.py export --stage parent-recheck --handoff $H/d25-parent-recheck-r1
$PY $I/parent_judge.py brief --stage parent-recheck --round r1 --batch-id r1-b01 > $D/briefs/parent-recheck-r1-b01.txt
$PY $OH validate --dir $H/d25-parent-recheck-r1
$PY $I/parent_judge.py import --stage parent-recheck --round r1
$PY $I/parent_judge.py decisions
$PY scripts/remediation/mechanical/parent.py waves --date $W      # once; prints the waves it made
$PY scripts/remediation/mechanical/parent.py plan --wave $W --write
A=scripts/remediation/mechanical/apply.py
$PY $A --lane parent-$W --emit
$PY $A --lane parent-$W --rehearse
$PY $A --lane parent-$W --probe-guards
$SLOT --stamp "${W}_mechanical-parent" -- $PY $A --lane parent-$W --apply
$PY $A --lane parent-$W --verify
$PY $A --lane parent-$W --rehearse-rollback
```

Take the batch ids from what `export` prints. Every parent wave is accepted before the first name wave: the
parent plan holds back a pair whose live name differs from the one its decision carries.

## 5. Names (D23)

`--hard` asks neither a name whose only point is a comma qualifier nor one that already is an English form of
its item; a name the site review flagged is asked in any case. `--hold` leaves out the sites with an open
identity and may be given more than once. A site with neither an English label nor an English article may take
the name an English page of a museum, an excavation, a ministry or a paper prints (never a Wikipedia page).

```bash
HOLD="--hold $RUN/ids/OPEN_IDENTITY.txt"
$PY $I/run.py --lane names export --stage name-clean-web --handoff $H/d23-name-clean-web-r1 --hard --exclude-retarget $HOLD
$PY $I/run.py --lane names brief --stage name-clean-web --round r1 --batch-id r1-b01 > $D/briefs/name-clean-web-r1-b01.txt
$PY $OH validate --dir $H/d23-name-clean-web-r1
$PY $I/run.py --lane names import --stage name-clean-web --round r1
$PY $I/run.py --lane names export-reask --stage name-clean-web --handoff $H/d23-name-clean-web-r2
$PY $I/run.py --lane names export --stage name-clean-recheck --handoff $H/d23-name-clean-recheck-r1 --hard --exclude-retarget $HOLD
$PY $I/run.py --lane names brief --stage name-clean-recheck --round r1 --batch-id r1-b01 > $D/briefs/name-clean-recheck-r1-b01.txt
$PY $OH validate --dir $H/d23-name-clean-recheck-r1
$PY $I/run.py --lane names import --stage name-clean-recheck --round r1
$PY $I/run.py --lane names --kind clean result --findings $D/names.jsonl
$PY $I/run.py --lane names --kind clean wave --wave $W $HOLD
$PY $I/run.py --lane names --kind clean plan --wave $W $HOLD
```

`--exclude-retarget` needs the result of lane D13 (`--lane retarget result`). Before D13 has one, leave the flag
out and add D13's population as a second `--hold $D/d13.txt` to all four commands, made with
`$PY -c "import json,sys; [print(json.loads(x)['id']) for x in open(sys.argv[1], encoding='utf-8')]" $RUN/IDENTITY_FUNNEL.jsonl > $D/d13.txt`. `wave` and `plan` refuse to run without
`--hold`. A site whose identity opened after the wave was chosen is skipped as `identity-open`, and a later
`wave` takes it once no `--hold` file names it. Run `result` before the next `wave`.

The write: the name with its key first, then the old name as an alias. The old address answers 301.

```bash
N=output/remediation/mechanical_names/name-clean/$W
$PY $A --lane name-clean-$W --emit
$PY $A --lane name-clean-$W --rehearse
$PY $A --lane name-clean-$W --probe-guards
$SLOT --stamp "${W}_mechanical-name-clean" -- $PY $A --lane name-clean-$W --apply
$PY $A --lane name-clean-$W --verify
$PY $A --lane name-clean-$W --rehearse-rollback
C=scripts/remediation/gallery_audit/chunk_writer.py
$PY $C $N/alias/chunk-001 --check
$PY $C $N/alias/chunk-001 --rehearse
$SLOT --stamp "name-clean-alias-$W-001" -- $PY $C $N/alias/chunk-001 --apply
$PY $C $N/alias/chunk-001 --readback
$PY $C $N/alias/chunk-001 --rehearse-rollback
$PY $I/run.py --lane names --kind clean verify --wave $W    # records the landed sites
$PY $I/run.py --lane names --kind clean result --findings $D/names.jsonl
```

The spoken names (`--kind spoken`) are not part of this lane. If they are made later: a comma-only name that
`--hard` left out counts as unsettled there and gets no spoken name.

## 6. Spot check, before each `apply`

Ten random sites of the wave, read by an agent that answered none of its questions: open the quoted page; is it
about exactly this site, and does the quote carry the new value? The plan with its evidence is
`output/remediation/qid_repair/ids/<W>/step-001/PLAN.jsonl`, `$N/PLAN.md` or
`output/remediation/mechanical_parent/<W>/PLAN.jsonl`. One wrong row: report it before the write. Two: stop.

## 7. Hand-over

```bash
$PY scripts/remediation/goal_status.py close --from $RUN/ids/CLOSING.jsonl
$PY scripts/remediation/goal_status.py close --from $RUN/names/clean/CLOSING.jsonl
```

The files hold rows only for sites with a finding in `$D/identity.jsonl` and `$D/names.jsonl`. `fixed` carries
the write's run stamp and time, and only when the write changed the part the finding names; `confirmed` and
`no-source` carry the evidence file and the time of the last answer; two `NONE` answers are `no-source`. A row is
the same in every `result`, so one that was appended before counts as known. `close` appends nothing when one row
fails and names it: then the findings are older than the review - make them again, then `result`.

- To D14: `$RUN/ids/DUPLICATES.jsonl` and the two carried-item skips of the waves.
- To the cards: every renamed site, because its card may still say the old name.
- To the texts: every site that has its first English article now, and every site whose item was replaced
  (its text may be about the wrong thing).
- To the fields: every site of an ids wave (the item brings periods, types and sources), and those whose
  `source_url` is empty now (`source_url` cells without a new value in the step's `PLAN.jsonl`).
- To the pictures: `$RUN/ids/OPEN_IDENTITY.txt`.
- The static export after the last name wave, once, as the campaign's close-out does it.
