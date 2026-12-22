# Pictures - driver playbook of the campaign of 2026-12-21 (package P6)

Order: 1. wrong pictures, 2. credits (D59), 3. missing pictures in stages of 150 (D17). Work from the
main checkout after the merge of `build/2026-12-21-images`. The playbook of 2026-11-10
(`output/remediation/final-2026-10-08/drivers/images/PLAYBOOK.md`, "OLD PB" below) stays the
reference for the refusal texts; where the two differ, this one counts. Everything that OLD PB marks
"available after the merge of build/track-a" is in the code now.

What is new against OLD PB:

| topic | now |
| --- | --- |
| model | every role answers on `claude-opus-5-6` (D159). No calibration (D154): never run `calibrate.py`, `clean_gold.py`, `prefilter_probe.py`, `standing.py correct\|rescore\|release` |
| wrong pictures | the site review looks at every picture; `derive-review` makes its findings the input of the re-check chain. OLD PB part F (the 178 MiniMax heroes) is not run: the review covers them, and stage 01 holds no site back |
| search | the geotag route runs for every point, sourced or not; the article images of up to 8 other Wikipedias; up to 6 names of the Wikidata item (aliases and other languages). About 3 more name queries and 3 more article queries per site |
| replacement prompt | `served-replace-v3`; a stage exported under v2 is still read and imported as v2 |
| two answers per change | a review run asks the replacement question of two agents (`export-confirm`); a new hero, a new thumbnail and every row that leaves the gallery rest on both |
| disk | `prune-handoff` per imported stage, `served_image/run.py prune-pictures` per planned run, and at most two D17 stages with pictures on disk (the code refuses the third) |

Measured read-only on 2026-12-21: 4,866 shown sites; 947 without any picture; 9 with a third-party
thumbnail only; 128 with an uncredited Commons thumbnail only (D59); 47 live heroes that the run of
2026-09-30 judged `other_site` (D15), all 47 still live.

## 1. Rules

- One production writer at a time over all lanes, in the write slot; none between 02:15 and 04:40
  UTC. One backup and restore drill per day before the first `--apply` (section 2).
- Disk: no new stage below 20 GB free on C:, stop below 15 GB. Read `df -h /c` before `pictures`,
  before every export and before every `fetch`.
- One fresh agent per batch; the brief is its whole prompt. Web stages: at most 12 agents over all
  lanes. Picture stages without web: at most 6.
- No new picture for a site whose identity is open (GOAL section 2). Open is a site whose identity the
  review calls wrong or unclear while `$LEDGER` holds no later `fixed` or `confirmed` row for it. One
  exception: when the review names the picture as the only part that is about another place
  (`"part": "picture"`), the picture does not wait, and what part A makes of it closes both findings.
  `derive-review` and `derive-sites` (part A) work that out themselves; part C takes the same list from
  `identity-open`. Leave `--ledger $LEDGER` out of all three only while that file does not exist: then
  every such site is open.
- Every wave starts with a spot check: 10 of 100 written pictures are looked at by an agent outside
  the lane. Below 95 % right the lane stops.
- `REFUSED: ...` is never repaired by deleting a record. Record files are written once.
- Wikimedia: the shared queue (`web_queue.py`, merged 2026-12-22) paces every request; one download job at a time.
  Until then an HTTP 429 in `PICTURE_REFUSALS.jsonl` or `CANDIDATE_REFUSALS.jsonl` is a missing
  answer, not a finding about the file: stop the lane for the time the answer names.

Save as `env.sh` beside this file, append the variables of a run when it is created, and source it in
every shell call:

```bash
cd /c/PythonProjects/AncientMap || exit 1
PY="./.venv/Scripts/python.exe -X utf8"
R=scripts/remediation
RUN=$R/image_roles/run.py;  D59=$R/image_roles/d59.py;  OH=$R/opus_handoff.py
SI=$R/served_image/run.py;  JR=$R/candidate_search/judge_run.py
IH=$R/import_hero/run.py;   IW=$R/import_hero/insert_writer.py;  CW=$R/gallery_audit/chunk_writer.py
DRV=output/remediation/final-2026-12-21/drivers/images
REVIEW=output/remediation/final-2026-12-21/review
LEDGER=output/remediation/final-2026-12-21/LEDGER.jsonl
WIKI=output/remediation/final-2026-10-08/wiki_cache
IMPORT=data/raw/ancient_nerds/ancient_nerds_original.geojson
OLD=output/remediation/candidate_search/candidates-2026-10-06
S0930=output/remediation/served_image/served-image-2026-09-30
OFFSITE=C:/PythonProjects/AncientMap-Offsite/images/wiki
OFFSITE_SH=/c/PythonProjects/AncientMap-Offsite/images/wiki
VPSWIKI=/var/www/ancientnerds/public/data/images/wiki
psqlf() { ssh -o ConnectTimeout=20 ancientnerds "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -At -F '|'" < "$1"; }
batches() { $PY -I -c "import json,sys; print('\n'.join(json.load(open(sys.argv[1],encoding='utf-8'))['batches']))" "$1"; }
refresh() { SH=$(cut -c1-8 "$1" | sort -u | tr '\n' ' '); ssh ancientnerds "tar -C $VPSWIKI -cf - $SH" | tar -C "$OFFSITE_SH" --skip-old-files -xf -; echo "exit ${PIPESTATUS[0]} ${PIPESTATUS[1]}"; }
```

## 2. Pre-flight, once per day

```bash
$PY $R/image_roles/standing.py check          # exit 0, three slots, each "owner decision D159 ..."
$PY $OH answer --help | grep -c claude-opus-5-6
df -h /c | tail -1
ssh ancientnerds 'tail -1 /var/www/ancientnerds/backups/$(date +%F)_remediation/DRILL_REPORT.txt'
#   "VERDICT: dump is restorable and matches production row-for-row." or, before the first --apply:
ssh ancientnerds "cd /var/www/ancientnerds/scripts/remediation && DO_DRILL=1 ./00_backup_and_drill.sh"
```

### The agent loop (every stage)

1. `batches <run>/EXPORT_<...>.json`: the batch ids. `$PY $OH validate --dir <handoff>`: what is open.
2. Per open batch one agent, its prompt the output of
   - image roles: `$PY $RUN brief --run-dir X --handoff H --stage <stage> [--round N] --batch-id B`
   - part A: `$PY $SI brief --run-dir X --handoff H --batch-id B`
3. Done when `validate` exits 0; then the import. `N answer(s) are not in shape`: move the named
   answer files to `$DRV/voided/`, have them answered again, import again.

## 3. Part A - wrong pictures

A picture is moved or removed only when two verdicts say it is not this site. The first is the site
review's (or, for the 47 of D15, the check of 2026-09-30), the second the re-check on the web by
another agent. (An answer on a review picture is `image_adversarial`'s; no other role imports.)

| the review says | first verdict | then the re-check says | result |
| --- | --- | --- | --- |
| wrong: other_place | `other_site` | `depicts` | stays, `confirmed` |
| wrong: not_the_site, region_or_type | `region_or_type` | `other_site` or `region_or_type` | replaced or removed |
| unclear, or wrong: unreadable | `unclear` | `other_site` or `region_or_type` | `unsettled`: one verdict only, a second run asks again (A17) |
| any, and the picture is the owner's own link of 2025 | as above | `region_or_type` | stays, listed, `owner` |
| region_or_type (wrong or unclear), owner's own link | - | not asked | stays, listed in `REVIEW_NOT_ASKED.jsonl`, `owner` |

An address that answers without a picture (HTTP 404, 410 ...) needs no second verdict. One that could
not be reached is `unsettled`: it counts as gone when the run of A17 cannot reach it either.

The other pictures of a site whose shown picture is denied are judged by two agents that get the same
question and know nothing of each other (A9 to A14):

| the two agents say | result |
| --- | --- |
| both `depicts` | may become the main picture: a gallery row first, else the Commons file |
| both against it | with a new main picture an `other_site` leaves the gallery and a region view stays below; without one both leave |
| both against it, `region_or_type` by at least one, the owner's own link | stays, listed in `chunks/STAYS.jsonl` |
| one for, one against | stays, listed in `chunks/STAYS.jsonl`; when the page falls back on it (outcome `removed`), A17 asks again |

Run it per finished block of the review. `$REVIEW/REVIEW.jsonl` keeps the rows of every earlier block:
`derive-review` looks at the runs beside `$S` and does not ask a finding twice (reason `an earlier run
has asked this finding`, with its result). A result `no answer imported yet` names a run that is not
finished: finish it, or delete its directory and derive again.

After the last block run it once for D15: `derive-sites` then names only the heroes of that list that
are still live and that no run beside `$S` took up; those and the sites with an open identity are listed
in `REVIEW_NOT_ASKED.jsonl`. A run directory must be named `served-image-<date>` with one letter or
`-name` behind it: the name is the journal stamp.

```bash
S=output/remediation/served_image/served-image-<date>-review1
HS=output/remediation/handoff/served-image-<date>-review1
```

| step | command | done / refused |
| --- | --- | --- |
| A1 | `$PY $SI read --run-dir $S` | prints sites and images |
| A2 | `$PY $SI derive-review --run-dir $S --review $REVIEW --import $IMPORT --ledger $LEDGER` | prints `sites`, `first_verdicts`, `not_asked` by reason. `"sites": 0` writes no `SITES.txt`: go to A16, without `--chunk` |
| A2 for D15 | `$PY $SI derive-sites --run-dir $S --verdicts-run $S0930 --review $REVIEW --ledger $LEDGER`, run name `...-os47`; then A3 to A17 as they stand (population `review`: `recheck` would move a hero on one answer) | `"heroes": 47` at most, `not_asked` by reason. `"heroes": 0` = nothing left to do |
| A3 | `refresh $S/SITES.txt` | `exit 0 0`: the offsite copy holds every file of these sites |
| A4 | `$PY $SI precheck --run-dir $S --sites $S/SITES.txt` | `PRECHECK.jsonl` |
| A5 | `$PY $SI context --run-dir $S --import $IMPORT --wiki-cache $WIKI` | one Wikipedia request per site |
| A6 | `$PY $SI export-check --run-dir $S --handoff $HS-check --population review --sites $S/SITES.txt` | prints `questions`, `unfetchable` |
| A7 | agent loop on `$HS-check` (web, 12 per batch) | validate ok |
| A8 | `$PY $SI import-check --run-dir $S` | `CHECK.jsonl` |
| A9 | `$PY $SI export-replace --run-dir $S --handoff $HS-replace --sites $S/SITES.txt` | prints `failed`, `questions`, `without_candidates`. `"questions": 0`: skip A10 to A13 |
| A10 | agent loop on `$HS-replace` (web) | validate ok |
| A11 | `$PY $SI import-replace --run-dir $S` | `REPLACE.jsonl` |
| A12 | `$PY $SI export-confirm --run-dir $S --handoff $HS-confirm` | the same questions for a second agent, without those whose answer moves nothing. `"questions": 0`: skip A13 |
| A13 | agent loop on `$HS-confirm` (web; never an agent that answered a `replace-` batch), then `$PY $SI import-confirm --run-dir $S` | `CONFIRM.jsonl` |
| A14 | `$PY $SI plan --run-dir $S`, then `$PY $SI prune-pictures --run-dir $S --handoff $HS-replace` and the same with `--handoff $HS-confirm` (each only when its export asked something) | `chunks/`, `chunks/STAYS.jsonl`; the candidate pictures are gone. `has no second one` = A12, A13 are missing |
| A15 | per chunk: section 6.2, then `$PY $SI accept --run-dir $S --chunk $S/chunks/chunk-001` | exit 0 = 0 deviations |
| A16 | `$PY $SI review-outcomes --run-dir $S --chunk $S/chunks/chunk-001` (one `--chunk` per accepted chunk) | `REVIEW_OUTCOMES.jsonl`: a row for the picture and, where the identity finding is about the picture alone, the same row for `identity`; prints `closing` and `open` |
| A16b | `$PY $R/goal_status.py close --from $S/REVIEW_OUTCOMES.jsonl` (the rows have the shape it reads) | `appended`; one row it cannot prove = nothing is appended |
| A17 | when A16 prints `one verdict against ...`: a new run (`...-review1b`): A1, then `$PY $SI derive-second --run-dir ${S}b --first-run $S`, then A3 to A16 | the first run's answer is the first verdict, another agent's the second. Only after A15: before it the page still shows the old picture |

`image <id>: ... refresh the offsite copy` in A6 or A9: that file is missing or has another size than
its row. Copy the one file (`scp "ancientnerds:$VPSWIKI/<id8>/<file>" "$OFFSITE_SH/<id8>/"`), export again.

What A16 leaves open: a picture that changed since the review, a site whose identity is open, an
unsettled one, a chunk not named with `--chunk`. The rows of `STAYS.jsonl` with the reason `the owner's
own link ...` go on the owner list; `confirmed_file` there is a Commons file both agents call a picture
of the site. A removed picture is closed as `fixed`; the site then
shows as a gap in `goal_status.py` until part C gives it a picture or its owner list entry.

A check answer that calls a loose museum find a wrong picture follows D127: a loose find counts only
when the picture itself shows where it comes from.

## 4. Part B - credits (D59), 128 Commons thumbnails and those part A made

```bash
C59=output/remediation/candidate_search/candidates-<date>-d59
H59=output/remediation/handoff/images-d59-<date>
I59=output/remediation/import_hero/insert-<date>-d59
```

| step | command | done / refused |
| --- | --- | --- |
| B1 | `$PY $D59 candidates --run-dir $C59` | prints `candidates`, `refused` by reason |
| B2 | `$PY $RUN pictures --run-dir $C59` | `refused` 0 |
| B3 | `$PY $RUN depicts-export --run-dir $C59 --handoff $H59-dep` | one question per site |
| B4 | agent loop `image-depicts`, `$PY $RUN import --run-dir $C59 --handoff $H59-dep --stage image-depicts` | `VERDICTS.jsonl` |
| B5 | `$PY $RUN recheck-export --run-dir $C59 --handoff $H59-rck01`; agent loop `--stage image-recheck --round 1` (web); `$PY $RUN import --run-dir $C59 --handoff $H59-rck01 --stage image-recheck --round 1` | one round |
| B6 | `$PY $RUN write-targets --run-dir $C59` | `TARGETS.jsonl` |
| B7 | INSERT wave (section 6.1) with `C=$C59 I=$I59 T=$DRV/d59` | `insert-accept` ok |
| B8 | `$PY $D59 outcomes --run-dir $C59 --insert-run $I59` | `D59_OUTCOMES.jsonl`, `D59_OWNER_LIST.jsonl` |
| B9 | `$PY $RUN prune-pictures --run-dir $C59` and `$PY $RUN prune-handoff --run-dir $C59 --handoff $H59-dep $H59-rck01` | gone |

Never run `search` on `$C59`.

## 5. Part C - missing pictures (D17), stages of 150

Stage `K` = 01, 02, ... The run directory must be named `d17-<date>-s<K>`: the two-stage limit and the
stage list read the name.

```bash
K=01
C=output/remediation/candidate_search/d17-<date>-s$K
H=output/remediation/handoff/images-d17-<date>-s$K
I=output/remediation/import_hero/insert-<date>-s$K
T=$DRV/stage-$K; mkdir -p $T $DRV/sql
cat > $DRV/sql/population_ids.sql <<'EOF'
SELECT u.id
  FROM unified_sites u
 WHERE u.source_id = 'ancient_nerds' AND u.scope_status IS DISTINCT FROM 'retired'
   AND NOT EXISTS (SELECT 1 FROM wiki_images w WHERE w.site_id = u.id AND NOT w.is_excluded)
   AND (coalesce(u.thumbnail_url, '') = ''
        OR (u.thumbnail_url ~* '^https?://'
            AND NOT (split_part(u.thumbnail_url, '/', 3) IN ('upload.wikimedia.org', 'thumb.wikimedia.org')
                     AND split_part(u.thumbnail_url, '/', 4) = 'wikipedia'
                     AND split_part(u.thumbnail_url, '/', 5) = 'commons')))
 ORDER BY (coalesce(u.thumbnail_url, '') = ''), u.id;
EOF
psqlf $DRV/sql/population_ids.sql > $T/POPULATION_IDS.txt
$PY $SI identity-open --run-dir $S --review $REVIEW --ledger $LEDGER --out $DRV/IDENTITY_OPEN.txt   # $S: the last run of part A
$PY -I -c "
import glob, json, sys
ids_file, open_file, out = sys.argv[1:4]
done = set()
for p in glob.glob('output/remediation/candidate_search/d17-*-s[0-9][0-9]*/POPULATION.jsonl'):
    done |= {json.loads(l)['site_id'] for l in open(p, encoding='utf-8') if l.strip()}
read = lambda p: [l.strip() for l in open(p, encoding='utf-8') if l.strip()]
ids, waiting = read(ids_file), set(read(open_file))
left = [i for i in ids if i not in done]
take = [i for i in left if i not in waiting][:150]
open(out, 'w', encoding='utf-8', newline='\n').write(''.join(i + '\n' for i in take))
print('population', len(ids), 'in earlier stages', len(ids) - len(left), 'identity open', len([i for i in left if i in waiting]), 'this stage', len(take))
" $T/POPULATION_IDS.txt $DRV/IDENTITY_OPEN.txt $T/SITES.txt
```

Make the list anew for every stage: it shrinks as the identity lane closes sites. Part C starts after the
review has seen every site, because a site without a review row is in no list.

`this stage 0` = part C is finished, apart from the sites whose identity is open.

| step | command | done / refused |
| --- | --- | --- |
| C1 | `$PY $RUN population --run-dir $C --sites $T/SITES.txt` | `POPULATION.jsonl` |
| C2 | `$PY $RUN fetch-entities --run-dir $C` | prints `asked`, `fetched` |
| C3 | `$PY $RUN identity-export --run-dir $C --handoff $H-idv --mode verify` and `$PY $RUN identity-export --run-dir $C --handoff $H-idr --mode research --found-nothing $OLD/CANDIDATE_REFUSALS.jsonl` | `REFUSED: no site to ...` = skip that half |
| C4 | agent loop on both (web), then `$PY $RUN import --run-dir $C --handoff $H-idv --stage identity-verify` and `$PY $RUN import --run-dir $C --handoff $H-idr --stage identity-research` | each prints `answers` |
| C5 | `$PY $RUN identity-apply --run-dir $C --stage identity-verify --stage identity-research` (only the imported ones), then C2 again | `POPULATION_2.jsonl`; its `identity_changed` rows go to the identity lane |
| C6 | `$PY $RUN search --run-dir $C --workers 2` | `CANDIDATES.jsonl`; prints `candidates_by_route` |
| C7 | `$PY $RUN pictures --run-dir $C` | `PICTURES.jsonl`. `REFUSED: 2 stages still hold their pictures`: finish and prune the oldest first |
| C8 | `$PY $RUN prefilter-export --run-dir $C --handoff $H-pre`; agent loop `image-prefilter`; `$PY $RUN import --run-dir $C --handoff $H-pre --stage image-prefilter`; `$PY $RUN prune-handoff --run-dir $C --handoff $H-pre` | `PREFILTER.jsonl` |
| C9 | `$PY $RUN depicts-export --run-dir $C --handoff $H-dep`; agent loop `image-depicts`; `$PY $RUN import --run-dir $C --handoff $H-dep --stage image-depicts`; `$PY $RUN prune-handoff --run-dir $C --handoff $H-dep` | `DEPICTS.jsonl`, `VERDICTS.jsonl` |
| C10 | round N = 1, 2, ...: `$PY $RUN recheck-export --run-dir $C --handoff $H-rck0N`; agent loop `--stage image-recheck --round N` (web); `$PY $RUN import --run-dir $C --handoff $H-rck0N --stage image-recheck --round N` | `REFUSED: no site waits for a re-check: write the targets` ends the rounds |
| C11 | `$PY $RUN write-targets --run-dir $C` | `"sites_to_fetch": 0` = no INSERT wave |
| C12 | INSERT wave (section 6.1) | `insert-accept` ok |
| C13 | only when `$I/INSERT_REFUSALS.jsonl` holds a `not_fetched` or `already_holds_the_file` line: the next candidate (section 6.1) | a second INSERT run `${I}b` |
| C14 | `$PY $D59 research-outcomes --run-dir $C --insert-run $I` (name every INSERT run of the stage in the order they ran; without one leave the option out) | `D17_OUTCOMES.jsonl`, `D17_OWNER_LIST.jsonl` |
| C15 | `$PY $RUN prune-pictures --run-dir $C` and `$PY $RUN prune-handoff --run-dir $C --handoff $H-rck01 ...` | the stage holds no picture |

Two stages overlap like this: while stage K is judged (C8 to C11), stage K+1 may search and download
(C1 to C7). Stage K+2 waits until stage K passed C15.

The 9 third-party thumbnails are in stage 01. After its INSERT wave is accepted:

```bash
N59=output/remediation/d59/d59-thumb-<date>
$PY $D59 null-read --run-dir $N59
$PY $D59 null-plan --run-dir $N59 --research-run $C --insert-run $I
#   section 6.2 on $N59/chunks/chunk-001, then
$PY $D59 null-accept --run-dir $N59 --chunk $N59/chunks/chunk-001
```

## 6. The writes

Exit codes of both writers: 0 ok; 1 refused, nothing sent; 3 not committed; 4 committed, read-back
differs; 5 timeout, unknown; 6 committed, unconfirmed; 7 a rehearsal did not roll back. On 3 to 7 do
not repeat the command: count the journal rows of the stamp first (6.3).

### 6.1 INSERT wave (parts B and C)

| step | command | done / refused |
| --- | --- | --- |
| W0 | the target check of OLD PB section 10.1, W0 (its snippet, unchanged) | `$T/CLAIM_SITES.txt`; `targets kept 0` = no wave |
| W1 | `$PY $JR insert-claims --run-dir $C --insert-run $I --sites $T/CLAIM_SITES.txt` | `IMPORT_CLAIMS.json` |
| W2 | `$PY $IH read --run-dir $I` | `READ.json` |
| W3 | `$PY $IH fetch --run-dir $I --root $OFFSITE --target insert --min-width 800 --min-height 300` | resumable; run it again after a network stop |
| W4 | `$PY $IH insert-plan --run-dir $I` | `chunk-001`..., `INSERT_REFUSALS.jsonl` |
| W5 | per chunk `$PY $IW $I/chunk-001 --check`, then `--rehearse` | exit 0 each |
| W6 | `$PY $IH transfer --run-dir $I --root $OFFSITE --rehearse`, then without `--rehearse` | `TRANSFER.json`: every file is on the VPS with its sha256 |
| W7 | per chunk `--apply`, `--readback`, `--rehearse-rollback` | exit 0 each |
| W8 | `$PY $IH insert-accept --run-dir $I`, `$PY $IH served --run-dir $I`, 6.3 | `"ok": true` twice |

The next candidate (C13), after W8 of the first wave and before C15, because the round shows the
downloaded pictures:

```bash
$PY $RUN recheck-export --run-dir $C --handoff $H-rck0N --insert-run $I     # REFUSED: no site waits = only the next line but one
#   agent loop and import as C10, until the export answers REFUSED: no site waits
$PY $RUN write-targets --run-dir $C --insert-run $I
#   then W0 to W8 with I=${I}b T=${T}b; from now on every call names --insert-run $I ${I}b
```

### 6.2 Chunk wave (part A and the third-party thumbnails)

```bash
$PY $CW <chunk> --check && $PY $CW <chunk> --rehearse
$PY $CW <chunk> --apply && $PY $CW <chunk> --readback && $PY $CW <chunk> --rehearse-rollback
```

### 6.3 Journal recount

```bash
ssh ancientnerds "docker exec ancient_nerds_db psql -U ancient_map -d ancient_map -At -c \"SELECT run_stamp, count(*), count(DISTINCT site_id_ref) FROM remediation_change_log WHERE run_stamp LIKE '<name of the run>%' GROUP BY 1 ORDER BY 1\""
```

15 rows per inserted picture; for a chunk the `rows` of its `CHUNK.json`.

### 6.4 After the writes

After every accepted INSERT wave `ssh ancientnerds "docker exec ancient_nerds_api nice -n 19 python -m pipeline.wiki_thumbs"`.
After the last wave of a day `ssh ancientnerds "docker exec ancient_nerds_api python -m api.services.rebuild_static"`
(never during a deploy). `card_stats` runs once, at the end of the campaign, by the orchestrator.

## 7. What to delete, and when

| what | when | command | size |
| --- | --- | --- | --- |
| candidate pictures (two copies, one per agent) and Commons downloads of a part A run | after A14 | `$SI prune-pictures --run-dir $S --handoff $HS-replace`, then with `$HS-confirm` | up to 2 GB for a full run |
| prefilter, depicts and re-check handoff pictures | after the import of that stage | `$RUN prune-handoff --run-dir X --handoff H [H ...]` | 0.08 / 0.30 / 0.28 MB per picture |
| downloaded pictures of a stage (`X/pictures/`) | after `insert-accept` and after the next-candidate round, never before | `$RUN prune-pictures --run-dir X` | 0.43 MB per candidate |

Each command refuses while its pictures are still needed and leaves every record, answer, prompt and
sha256. With them a finished stage keeps the two production reads of its INSERT run (about 39 MB each)
and its text records.

Not deleted: `$HS-check/images` (its manifest names the pictures: `validate` would fail), any
`READ.json`, `CHECK.jsonl`, `REPLACE.jsonl`, `$S0930`, `$OLD/CANDIDATE_REFUSALS.jsonl` (C3 reads it),
and everything this campaign did not make. No step here reads `$OLD/pictures`.
