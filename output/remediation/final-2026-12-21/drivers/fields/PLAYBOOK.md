# Playbook: lane wd5s - every open and every flagged field of a site, asked once

Written 2026-12-22 for the campaign of `GOAL_2026-12-21.md` (D160). It takes a list of sites to accepted
writes. Decisions: D136 with D137 (an epoch word dates by its band, a stated year wins), D159 (every role on
`claude-opus-5-6`, no calibration), D19 (coast tolerance of a point), D13 (moved records).

What is asked, per site in one question: `coordinates`, `period_start`, `site_type`, `source_url`, `country`.

| why | when |
| --- | --- |
| `referent-changed` | D13 moved the record: point, type and start are asked, sourced or not; D13's point is the lead |
| `empty` | the field holds nothing (who emptied it does not matter) |
| `review-wrong`, `review-unclear` | the latest review round says so; a wrong location asks the country too. A value written after the review read the site is not asked |
| `unsourced-point` | no lane sourced the point and the last pass kept none |
| `place-refused` | an earlier run could not write the point or the country because the two would not have agreed: when one is asked again, the other comes along |

The first reason that holds and is not settled opens the field. A moved record whose `referent-changed` question
is settled is therefore asked again when a later review finds something at the new place.

An `unresolved` answer changes nothing: the value stays and the site goes to the owner list. A road, wall,
aqueduct, canal, limes, valley or region is not asked for a point, nor an earthwork whose name says wall, dyke or
ditch; it stands in `LEFT_POINTS.jsonl` and on the owner list. Classes that only frame a place ("archaeological site", "Kulturdenkmal", the park around a dug city)
do not count as an area, and neither the type of a moved record nor one a review calls wrong decides this.
OpenStreetMap, GeoNames and Mapcarta are refused as the source of a point.
The name is not asked. A missing Wikidata id belongs to builder `ids`.

Measured on 2026-12-22 on a fresh export with review round 1 (4,866 sites) and without D13: 1,397 sites, 1,871
fields (837 starts, 523 points, 344 types, 120 source links, 47 countries), 43 points left for the owner list.
Without the review: 813 sites, about 1,030 fields.

## 0. Shell

```bash
cd /c/PythonProjects/AncientMap          # the main checkout, after branch build/2026-12-21-fields is merged
export PYTHONIOENCODING=utf-8
PY=./.venv/Scripts/python.exe
F=scripts/remediation/fields
OH=scripts/remediation/opus_handoff.py
L=2026-12-22                             # the run's label: a date, a letter behind it for a further run
P=output/remediation/fields/wd5s/$L      # must lie there: the write lane and the owner list look for it
HV=output/remediation/fields/wd5s/harvest-$L
H=output/remediation/handoff/fields-wd5s-$L
SITES=output/remediation/fields/wd5s/SITES-$L.jsonl
REVIEW=output/remediation/final-2026-12-21/review/REVIEW.jsonl
REF=$(ls output/remediation/final-2026-10-08/identity/retarget/waves/*/HANDOFF_POINT_TYPE.jsonl 2>/dev/null)
FOUND="--review $REVIEW"; [ -n "$REF" ] && FOUND="$FOUND --referent $REF"
SLOT="$PY scripts/remediation/write_slot.py --owner fields --wait 3600"   # builder `write`
mkdir -p $P
```

`--review` and `--referent` can each be left out. `list` and `build` need the same ones, so use `$FOUND` in both.

## 1. Read production, refresh the harvest

```bash
cp -rl output/remediation/fields/wd5x/harvest $HV      # hard links: every tool replaces a file, none edits one
$PY $F/open_fields.py export --out $P                  # read-only SELECTs
$PY $F/harvest.py --root $HV export                    # read-only SELECT; run directly after the one above
$PY $F/harvest.py --root $HV fetch                     # Wikimedia, only what is new or changed since
$PY $F/classify.py --root $HV unmapped                 # must print []
```

`build` refuses a site whose point or source link differs between the two exports: run both again.

## 2. The list, then the questions

```bash
$PY $F/open_fields.py list --out $P $FOUND --to $SITES                       # every site with something to ask
$PY $F/open_fields.py list --out $P $FOUND --to $SITES --sample 40 --seed 7  # or a pilot of 40
$PY $F/open_fields.py build --out $P --root $HV --sites $SITES $FOUND
$PY $F/handoff.py copy-hints --run $P --from output/remediation/fields/wd4/ORIGINAL_PERIODS.jsonl
$PY $F/handoff.py export --run $P --handoff $H-r0 --batch-size 6
```

`SITES` is one line per site, exactly `{"site_id": "...", "reason": "..."}`. A list of your own works as well: a
site that is unknown, retired or has nothing to ask is refused by name and nothing is written. Leave out the
sites D13 still has to decide. `build` counts what it did not ask (`skipped`, `left_points`).

After a pilot was written, the next `list` with a new label leaves its fields out by itself. The counts under
`skipped` say why: `asked-before` is settled, `not-yet-written` is a confirmed value whose write step is not
accepted yet, `stale-finding` is a review of a value written (or a record moved) since.

A moved record and the Wikipedia cache: the cache still holds the article of the old place. The run knows its moved
records (`moved` in `CLASSIFIED.jsonl`): `wiki-text --run` and the re-check show such a site only an article it
names now, and tell the agent to read the new one live. The cache needs no refresh for this lane.

## 3. Ask, import, ask again

```bash
$PY $F/handoff.py brief --run $P --handoff $H-r0 --batch-id wd5s-r0-b0001    # the whole instruction of one agent
$PY $OH validate --dir $H-r0
$PY $F/handoff.py import --run $P                                            # fetches every quoted page
$PY $F/handoff.py export-reask --run $P --handoff $H-r1                      # when REASK.json names fields
```

- One new agent per batch; it records its answers itself. It needs WebSearch and Bash.
- Re-ask, answer, validate, import once more as `-r2` at most.

## 4. The adversarial re-check of every changed value

```bash
$PY $F/adversarial.py select --run $P --seed 20261222 --keep-share 1.0
$PY $F/adversarial.py export --adv $P/adv --handoff $H-adv-r0
$PY $F/adversarial.py brief --adv $P/adv --handoff $H-adv-r0 --batch-id ID   # ids: the directories of $H-adv-r0
$PY $OH validate --dir $H-adv-r0
$PY $F/adversarial.py import --adv $P/adv
$PY $F/adversarial.py export-reask --adv $P/adv --handoff $H-adv-r1          # only when the import leaves cells open
$PY $F/adversarial.py apply --run $P
```

An agent never re-checks a site it researched. After `select` the import of step 3 is locked. `plan.py wave`
refuses a run without `apply`.

A rejected value is not written. A start read from a period word falls with it when it was read with that type or
country and another band follows without it: `apply` prints `period_start:held-with-its-type` and lists the cell in
`adv/OWNER.jsonl`.

**Asking again.** Rejected, held and refused fields can be asked once more: accept the write of this run first
(step 6), then run steps 1 to 6 under a new label (`L=2026-12-22b`) with the same `$FOUND`. `list` finds them by
itself. The question shows the earlier quote and what became of it (the reject, or the refusal of the write), which
often names the better value; a refused point and its country are asked together. A question is asked at most twice.
An owner's veto and an `unresolved` answer are final for the same reason; a new review finding is a new question.

## 5. Spot check before the write

40 confirmed replacements (all when there are fewer), read by one fresh agent on the live pages: right, wrong or
debatable. The bar is 95 % right (O3); below it, stop and fix the rule. The draw:

```bash
$PY -X utf8 -c "
import json, random, sys
rows = [json.loads(x) for x in open(sys.argv[1] + '/DECISIONS.jsonl', encoding='utf-8')]
rows = [r for r in rows if r['decision'] == 'replace']
random.Random(1).shuffle(rows)
for r in rows[:40]:
    print(json.dumps({k: r[k] for k in ('site_id', 'name', 'field', 'stored', 'value', 'quotes')}, ensure_ascii=False))
" $P > $P/SPOTCHECK.jsonl
```

## 6. Write

Today's backup and restore drill first (`write_slot.py` refuses without it).

```bash
$SLOT --stamp "%\_fields-wd5s-%" -- bash scripts/remediation/wd5_wave.sh $L $P wd5s
```

It plans the wave and takes each step of at most 100 sites through emit, verify, rehearse, probe-guards, apply,
verify, rehearse-rollback and accept. The lanes are `fields-wd5s-$L-sNNN`, the files lie under
`output/remediation/fields/wd5s/write/$L`. It stops at the first non-zero exit; run it again and it goes on after
the last accepted step. Never `git add` a `PLAN.jsonl`.

Refusals in `SKIPPED.jsonl` worth reading: `country-changes` (the point lies in another country than the one the
site will say), `country-and-point` (country and point would disagree, so neither is written),
`journal-disagrees` (the value changed since the export). All three open their question again under a new label
("Asking again" in step 4).

## 7. After the last step

```bash
$PY $F/plan.py handoff --stage wd5s --wave $L          # HANDOFF.json: starts, source links, countries written
$PY scripts/remediation/owner_list_final.py build      # finds the run by its RUN.json
```

- New starts go to the scope check, new source links to builder `ids`, new countries to the text lanes.
- One card_stats wave and one static export after all lanes, never per lane.
- `goal_status.py close` takes the journal's run stamp of the step as proof of `fixed`.

## Known limits

- A period word is read with the type and country the same answer gives and the re-check confirms. When the write
  plan then refuses that type or country (`SKIPPED.jsonl`), the start is still written: check its band by hand.
- An item that is the valley or glen around the site leaves the site's point on the owner list (three cairns and
  carvings of Kilmartin Glen); give such a site its own item first (builder `ids`).
- "Middle to Late Bronze Age" is read as both phases, in every language of the word list, and the question asks for
  the first. A late phase without a name of its own is dated by its own start where `periods.LATE_STARTS` holds one
  (late La Tène, late Hallstatt, Late Saxon) and else by the end of the epoch.
- The word lists of other languages hold the frequent forms. A refused answer names the period its quote was read
  as; when a right word is missing, add it to `FOREIGN` in `period_words.py` with a test.
- The Irish grid and a MGRS reference are not read; such a point needs degrees from another page.
- `import` reads a page with a plain GET. Historic England and the Portuguese register may answer 403: the field
  is `held` then, and the agent should quote another page.
