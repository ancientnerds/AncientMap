# Playbook: lane D13 - records that point at the modern town instead of the ancient site

Written 2026-12-21 for the campaign of `GOAL_2026-12-21.md`. It replaces the playbook of 2026-11-10
(`final-2026-10-08/drivers/d13-retarget/PLAYBOOK.md`), whose sections 5 and 7 still explain every exit code
and refusal of the write steps. Decisions: D13, D83 (a target may have no Wikidata item and no English
article), D159 (every role on `claude-opus-5-6`, no calibration), D162 (a retirement or a merge needs two
agreeing sourced answers), O20 (a card of the wrong subject is cleared).

State on 2026-12-21: no round was ever asked. 4,866 visible sites, 547 of them in the funnel. Of the 32 gold
answers 30 were KEEP and 2 RETARGET (Chania to Kydonia, Ravenglass to Glannoventa); both records still show
the town.

## 0. Shell

```bash
cd /c/PythonProjects/AncientMap            # the main checkout, after branch build/2026-12-21-d13 is merged
export PYTHONIOENCODING=utf-8
PY=./.venv/Scripts/python.exe
I=scripts/remediation/identity
OH=scripts/remediation/opus_handoff.py
RUN=output/remediation/final-2026-10-08/identity      # the shared discovery directory of all identity lanes
L=$RUN/retarget
D=output/remediation/final-2026-12-21/drivers/d13
H=output/remediation/handoff/ident-retarget
REVIEW=output/remediation/final-2026-12-21/review     # the site review's run directory
SLOT="$PY scripts/remediation/write_slot.py --owner d13 --wait 3600"   # builder `write`; one write at a time
mkdir -p $D/briefs $D/logs $D/spotcheck $D/basis-before
```

Never `git add` a `PLAN.jsonl` (it trips gitleaks).

## 1. The population: funnel, extra ids, leads

`$D/EXTRA.txt` names the sites to ask although no funnel signal fires on them, one id per line:

```bash
# Bimaran, Phylaki, Shahhat: they left the funnel only because their town text was cleared
printf '%s\n' 89823dee-539f-45c3-aebf-e6a84cd0151f 71f6f6f1-0cc8-4e43-9f9f-89ae7a635ffa \
  b24418d7-adfc-4d2a-89a3-f57ef83bd2c1 > $D/EXTRA.txt
# town and village records without an item (64 on 2026-12-21): the item signal cannot see them
echo "SELECT u.id FROM unified_sites u WHERE u.source_id = 'ancient_nerds' AND u.scope_status IS DISTINCT FROM 'retired' AND u.site_type IN ('Village', 'City/town/settlement') AND NOT EXISTS (SELECT 1 FROM site_external_ids e WHERE e.site_id = u.id AND e.kind = 'wikidata_qid') ORDER BY u.id" \
  | ssh ancientnerds "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t" >> $D/EXTRA.txt
# the site review's identity findings: the ids for the funnel, the findings as leads for the question
$PY scripts/remediation/site_review/run.py findings --run $REVIEW --aspect identity --ids $D/REVIEW_IDS.txt --out $D/LEADS.jsonl
cat $D/REVIEW_IDS.txt >> $D/EXTRA.txt
```

Discovery, once for all identity lanes; nobody runs it again until this lane's last wave is accepted. It must
be read with this branch's `export.py`: the question shows the whole description (`description_full`), which an
older `EXPORT.jsonl` does not hold.

```bash
cp $RUN/EXPORT.jsonl $RUN/IDENTITY_FUNNEL.jsonl $RUN/COUNTS.json $D/basis-before/
$PY $I/export.py                                        # read-only production read
$PY $I/funnel.py --fetch --extra $D/EXTRA.txt           # --fetch asks Wikidata only for items the harvest lacks
```

A listed site without a signal stands last, at tier `listed`. An id the map does not show is refused, and so
is a lead whose site is not in the funnel. To ask only the review's sites, give their id file as
`--sites-file` to `export` (section 2) instead of asking the whole funnel.

Publish the ids of the funnel to the other lanes: no new text, card, picture or name for them until this lane
has a verdict. The sites without a text (35 in the funnel, with Phylaki and Shahhat 37) are asked first and
stay out of WN until then; so do the 7 funnel sites of the unaccepted WN pilot (Luoyang, Bhimashankar
Buddhist Caves, Acropolis of Tlos, Negrine, Zadar, Ancient Eleon, Ponferrada).

## 2. Asking

`--sites-file` takes precedence over `--pilot`; a decided site is never asked again. The leads file goes to
every `export` of the web stage, never to the re-check (it is refused there: the reviewer judges the proposal
on its own).

```bash
# pilot: 20 ids in $D/PILOT.txt, one per line, with Chania 6b978047-cbc3-4901-9d6d-7fb40104f015,
# Ravenglass 7b3f1698-60de-4e2f-98cc-f405bfa01478 and Bayston Hill 1b68e8c4-22fd-4e5a-8708-92fb516034f0
$PY $I/run.py --lane retarget export --stage retarget-web --handoff $H-web-r1 --sites-file $D/PILOT.txt --leads $D/LEADS.jsonl
```

The stage loop, the same for every round of both stages (`rN` is the round the export printed):

```bash
$PY $I/run.py --lane retarget brief --stage retarget-web --round r1 --batch-id r1-b01 > $D/briefs/web-r1-b01.txt
$PY $OH validate --dir $H-web-r1
$PY $I/run.py --lane retarget import --stage retarget-web --round r1
$PY $I/run.py --lane retarget status --stage retarget-web
```

- One new agent per batch of 5; the brief is its whole instruction. An agent that answered a site's web
  question never re-checks it.
- No `--calibration` (D159/D154). One import per stage at a time, only of the newest round.
- An import fetches every cited page and reports `pages`. `asked again` counts pages an earlier import kept
  as failed (no status, 403, 429, 5xx) that were fetched once more; a 404 stays as it is.

Then the re-check of every decided verdict that is not KEEP, and the result:

```bash
$PY $I/run.py --lane retarget export --stage retarget-recheck --handoff $H-recheck-r1
$PY $I/run.py --lane retarget result
```

Pilot check by one fresh agent (reads the cited pages of every non-KEEP and of 5 KEEPs, writes
`$D/spotcheck/PILOT.json`). Known cases: Chania is Kydonia, Ravenglass is Glannoventa, Bayston Hill has a
hillfort whose item Q17646915 has no English article. Stop on a refuted non-KEEP, on more than one refuted
KEEP, or on more than 6 of 20 held.

The rest: the ids without a text first (`--sites-file`), then `export` without `--sites-file`; held sites with
`export-reask`, at most twice per stage, only after the whole population was asked.

```bash
$PY $I/run.py --lane retarget export --stage retarget-web --handoff $H-web-r2 --leads $D/LEADS.jsonl
$PY $I/run.py --lane retarget export-reask --stage retarget-web --handoff $H-web-r3
```

What the answer may say (contract `d13-v2`): KEEP, RETARGET, RETIRE, MERGE, and for each of them
`modern_text`: one clause of the stored description that is about the modern place, or null. A RETARGET may
have `qid` and `enwiki_title` null. Then the name is the one the `source_url` page gives, that page is a
scholarly one (no wiki, map database, travel or social page), and a quote on a scholarly page is the coordinate
pair itself, within 1 km of the values given; the re-check is shown that quote with its page and asked about it.
An English article always needs its item. An item without an article needs its own coordinates (P625), and is
held when its Wikidata entry links an English article (a sitelink marked as a redirect is none). A target's name
is always in Latin letters; an item without such a name takes the one of the `source_url` page.

`modern_text` is asked about the whole stored description, not the 600 characters the other identity lanes see.

## 3. The lists of `result` (`$L/`)

| file | who takes it |
| --- | --- |
| `RESULT.jsonl` | every asked site with verdict and state |
| `RETIRE_LIST.jsonl` | `mechanical/scope_agree.py` (two agreeing answers, D162), the commands below: `{site_id, verdict, reason, first, second}`, each half with `answer_path`, `url`, `quote` |
| `MERGE_LIST.jsonl` | the duplicate lane (`identity/dup_judge.py`); nothing is merged here |
| `MODERN_TEXT.jsonl` | records that stay (KEEP, or a change the re-check rejected) with a text about the modern place: lane WC on these ids, and the image re-check |
| `OWNER_LIST.jsonl` | rejected, held, waiting and skipped sites; `owner_list_final.py` requires it again |
| `WAVE_SKIPS.jsonl` | what a wave could not write, with the reason |

The confirmed retirements are written with the reader of builder `write` (branch
`build/2026-12-21-write`, merged first). `RW` is a wave label no other scope plan uses (no directory
`output/remediation/mechanical_scope_window/$RW` yet); a file holds at most 100 sites. A line whose two answers do
not agree, or whose quote is gone from its page, is in `SKIPPED.jsonl` of that directory and goes on the owner list.

```bash
RW=2026-12-22
M=scripts/remediation/mechanical
$PY $M/scope_agree.py plan --wave $RW --file $L/RETIRE_LIST.jsonl    # read-only; fetches the cited pages
for s in emit rehearse probe-guards apply rehearse-rollback; do
  $SLOT --stamp ${RW}_mechanical-scope-window -- $PY $M/apply.py --lane scope-window-$RW --$s || break
done
$PY $M/scope_owner.py verify --wave $RW                             # read-only; 0 deviations
```

## 4. One wave: links, name, alias

First wave 20 sites, taken through section 5 before the next is selected; later at most 100. Day's backup and
restore drill first. `plan-links` runs exactly once per wave.

```bash
W=2026-12-22
$PY $I/run.py --lane retarget wave --wave $W --limit 20
$PY $I/run.py --lane retarget plan-links --wave $W
for c in check rehearse probe-guards apply verify rehearse-rollback; do
  $SLOT --stamp ${W}_d13-links-001 -- $PY $I/run.py --lane retarget step $c --wave $W || break
done
$PY $I/run.py --lane retarget chain-done --wave $W --stage-name links --stamp ${W}_d13-links-001 --sites ID1 ID2
```

- `--sites` lists the wave's sites less those of `$L/waves/$W/LINKS_SKIPPED.jsonl`; leave `--sites` out only
  when nothing was skipped.
- A target without an item or article loses the town's row of that kind; its `source_url` becomes the
  scholarly page.
- The link skips `name-key-taken` (another shown site already has the new name) and
  `name-planned-for-another-site` (another site of the wave gets it) hold for a target with an item too: nothing
  of the site is written, the pair is a duplicate question (D14) and stands in `WAVE_SKIPS.jsonl`.
- `probe-guards` now picks a planned site with an English Wikipedia `source_url` and stored links, or another
  curated one; the SELECT the old playbook ran before it is no longer needed.
- Exit 1, 3 or 7: nothing was written. Exit 4, 5 or 6 of `apply`: never apply again, read the journal.

```bash
$PY $I/run.py --lane retarget plan-names --wave $W        # only after the link step is verified
for s in emit rehearse probe-guards apply verify rehearse-rollback; do
  $SLOT --stamp ${W}_mechanical-retarget-name -- $PY scripts/remediation/mechanical/apply.py --lane retarget-name-$W --$s || break
done
C=output/remediation/mechanical_names/retarget-name/$W/alias/chunk-001   # only when plan-names named a chunk
for s in check rehearse apply readback rehearse-rollback; do
  $SLOT --stamp retarget-name-alias-$W-001 -- $PY scripts/remediation/gallery_audit/chunk_writer.py $C --$s || break
done
$PY $I/run.py --lane retarget chain-done --wave $W --stage-name name --stamp ${W}_mechanical-retarget-name --sites ID1 ID2
$PY $I/run.py --lane retarget chain-done --wave $W --stage-name alias --stamp retarget-name-alias-$W-001 --sites ID1 ID2
$PY $I/run.py --lane retarget verify --wave $W            # 0 deviations, or the wave is not accepted
$PY $I/run.py --lane retarget handoffs --wave $W
```

A `name-unchanged` site (the record already bears the ancient site's name) is part of `--sites` for `name` and
`alias` like the others: it is read back from production, not treated as skipped. When `plan-names` prints
`"cells": 0`, skip the two write loops and record the stages.

## 5. The follow-up of a wave (`$L/waves/$W/HANDOFF_*.jsonl`)

Order: point and type, description, gallery, period, card. After each accepted write record it with
`chain-done --stage-name point_type|description|gallery|period|card --stamp THEIR_STAMP --sites ...`;
`chain-ready --stage-name S` lists the sites a stage may start on.

| list | lane |
| --- | --- |
| `HANDOFF_POINT_TYPE`, `HANDOFF_PERIOD` | fields lane with the reason `referent-changed` (change 6, builder `fields`), one run for point, type and period |
| `HANDOFF_DESCRIPTION` | `lane: "WC"`: a WC site-list run on the ids; what it leaves without a text goes to WN. `lane: "WN"` (no English article): the WC run drops the town's sentences, then WN writes. Only after links and name are written: both ask about the stored values |
| `HANDOFF_GALLERY` | the image re-check against the new identity, then the picture search for sites left empty |
| `HANDOFF_CARD` | clear the town's card (O20) with the card lane, then the site may get a new one |

A D83 site gets no Short. No separate marker is written for it.

After the last wave: names in other languages (`pipeline.wikidata_name_backfill --apply`), the static rebuild
shared with the other lanes, `static_export_check.py --curated`, and 5 renamed pages read live.
