# Descriptions of the 2026-12-21 campaign: new, replaced, Wikipedia-based

From the site list to the accepted write. Three flows, then the write they share. Rules: O32 (every text judged),
O33 (pinned articles), O34 (replacement); procedure: `docs/procedures/SENTENCE_CHECK.md` 11.4, 12.7, 12.8.
Run everything from the main checkout after the branch is merged. Every call starts with

    . /c/PythonProjects/AncientMap/output/remediation/final-2026-12-21/drivers/texts/env.sh; R=wn-2026-12-DD

**A round is always the same three things**, here written `ROUND <suffix> <brief command>`:

    briefs $R <suffix> <brief command>     # $D/briefs/$R-<suffix>/<batch>.txt; one NEW agent per file, its text is the
                                           # whole instruction; the brief names the model and role it records with
    $OH validate --dir $H/$R-<suffix>      # "ok": true, nothing missing, stale or malformed; else re-ask that batch

At most 12 agents that use the web over all lanes (`web_rules.MAX_PARALLEL_WEB`; one shared queue). An import, once started,
runs to its `WC_EXIT=` line. `N=$(next_ordinal)` is taken once per run and written down: both builds use the same N.

## A. A site without a text (323 today)

    $C read   --run-dir $RUNS/$R
    $SR findings --run $REV --out $RUNS/$R/FINDINGS.jsonl
    $C leads  --run-dir $RUNS/$R --runs-root $RUNS --findings $RUNS/$R/FINDINGS.jsonl --out $RUNS/$R/LEADS.jsonl
    $C export --run-dir $RUNS/$R --handoff $H/$R-w --wn --sites SITES.txt --leads $RUNS/$R/LEADS.jsonl
    #   without --sites: every shown site without a text. In parts: --limit 80, the next run also --after $RUNS/$R
    # ROUND w brief
    $C import        --run-dir $RUNS/$R --handoff $H/$R-w
    $C verify-export --run-dir $RUNS/$R --handoff $H/$R-v
    # ROUND v verify-brief
    $C verify-import --run-dir $RUNS/$R --handoff $H/$R-v          # one verification round, never a second
    N=$(next_ordinal); echo $N
    $C build         --run-dir $RUNS/$R --first-batch $N           # not_planned: empty (stays empty, D22), to-repair

The repair of `to-repair`, a run of its own (skip it when nothing is there). It takes the same steps as R from ROUND w on:

    $C revise-export --run-dir $RUNS/$R-r1 --handoff $H/$R-r1-w --from $RUNS/$R --after verify
    #   then with R=$R-r1: ROUND w brief, import, verify-export, ROUND v verify-brief, verify-import, build (a new N)

The judge reads every text, in R and in R-r1 each (a run whose `plan.batches` is 0 has nothing to judge):

    $C judge-export --run-dir $RUNS/$R --handoff $H/$R-j
    # ROUND j judge-brief
    $C judge-import --run-dir $RUNS/$R --handoff $H/$R-j
    $C judge-drops  --run-dir $RUNS/$R                             # look; then, always, also without a drop:
    $C judge-drops  --run-dir $RUNS/$R --apply
    $C build        --run-dir $RUNS/$R --first-batch $N            # again, the same N: the plan that is written

The last repair, of what the judge left out of both; then R-r2 goes the way of R-r1, judge included, and no further:

    $C revise-export --run-dir $RUNS/$R-r2 --handoff $H/$R-r2-w --from $RUNS/$R --from $RUNS/$R-r1 --after judge

Go to **Write** with every run that planned something: `RS="$R $R-r1 $R-r2"`.

## B. A text that is replaced (lane L or N, or any text under 300 characters)

Only the list and the export differ from A; the old text stays live until the new one is written.

    $C read   --run-dir $RUNS/$R
    $SR findings --run $REV --aspect description --out $RUNS/$R/DESC.jsonl
    $C replace-sites --run-dir $RUNS/$R --findings $RUNS/$R/DESC.jsonl --review $REV/REVIEW.jsonl --thin --out $RUNS/$R/REPLACE.txt
    #   REPLACE.txt, REPLACE.txt.reasons.jsonl (why, which sentences have a finding), .report.json (refused, by reason).
    #   Without --thin: only texts with a finding. `phase4-text` among the refused is flow C. A finding about a text
    #   that is no longer live is left out (`findings_left_out`, `text-changed-since`): only a new review round names it.
    $C leads  --run-dir $RUNS/$R --runs-root $RUNS --findings $RUNS/$R/DESC.jsonl --out $RUNS/$R/LEADS.jsonl
    $C export --run-dir $RUNS/$R --handoff $H/$R-w --wn --sites $RUNS/$R/REPLACE.txt --replace $RUNS/$R/REPLACE.txt.reasons.jsonl --leads $RUNS/$R/LEADS.jsonl --limit 80

Then A from `ROUND w brief` to its end, unchanged. New among the reasons: `fewer-than-the-old-text` (fewer judged
sentences than the old text has without a finding). Those sites, the empty and the unrepaired ones keep the old text.
After R-r2 (name only the runs that exist), their sentences **proven wrong** are dropped by a list run, flow C from
`defect-sites` on, with a read of its own:

    leftover $RUNS/$R/REPLACE.txt $R $R-r1 $R-r2 > $D/logs/$R-left.txt    # with --limit: only once every part is through
    Q=wcl-2026-12-DD; $C read --run-dir $RUNS/$Q
    $C review-defects --run-dir $RUNS/$Q --findings $RUNS/$R/DESC.jsonl --review $REV/REVIEW.jsonl --only $D/logs/$R-left.txt --out $RUNS/$Q/DEFECTS.jsonl
    $C defect-sites   --run-dir $RUNS/$Q --defects $RUNS/$Q/DEFECTS.jsonl --proven-only --out $RUNS/$Q/SITES.txt

(`review-defects` refuses with "no finding" when none of them has one: then nothing is left to do.)

## C. A Wikipedia-based text (lane W or S): sentence by sentence, on its pinned article

A sentence goes only when a source contradicts it, when it is about another place, or when it has lost its referent;
the first two with a quote code finds.

    $C read           --run-dir $RUNS/$R
    $SR findings --run $REV --aspect description --out $RUNS/$R/DESC.jsonl
    $C review-defects --run-dir $RUNS/$R --findings $RUNS/$R/DESC.jsonl --review $REV/REVIEW.jsonl [--only IDS.txt] --out $RUNS/$R/DEFECTS.jsonl
    $C defect-sites   --run-dir $RUNS/$R --defects $RUNS/$R/DEFECTS.jsonl --out $RUNS/$R/SITES.txt
    #   lane L and N texts are in it too unless --only lists the W and S ones: replace-sites' report, refused.phase4-text
    $C export --run-dir $RUNS/$R --handoff $H/$R-r1 --sites $RUNS/$R/SITES.txt --defects $RUNS/$R/SITES.txt.report.json --limit 100
    # ROUND r1 brief
    $C import        --run-dir $RUNS/$R --handoff $H/$R-r1
    $C export-reask  --run-dir $RUNS/$R --handoff $H/$R-r2         # "left nothing to re-ask": skip to verify-export
    # ROUND r2 brief
    $C import        --run-dir $RUNS/$R --handoff $H/$R-r2
    $C verify-export --run-dir $RUNS/$R --handoff $H/$R-v
    # ROUND v verify-brief
    $C verify-import --run-dir $RUNS/$R --handoff $H/$R-v
    $C verify-export --run-dir $RUNS/$R --handoff $H/$R-v2         # "nothing to verify": skip to build
    # ROUND v2 verify-brief
    $C verify-import --run-dir $RUNS/$R --handoff $H/$R-v2
    N=$(next_ordinal); echo $N
    $C build         --run-dir $RUNS/$R --first-batch $N

`not_planned`, all of them keep their text: `unchanged`; `defect-kept` (the note was wrong, `defects_kept` lists it);
`unproven-drop` (a sentence would have gone for a reason the rule does not know). Before the judge, read two lists of
the build's output (`SUMMARY.json`, `pinned`):

- `referent_lost`: sentences dropped on one agent's word, with the sentence before and the note. Where the sentence does
  say what it speaks of, put the site's id into `$RUNS/$R/HOLD.txt` (one per line) and build again with the same N:
  `held`, it keeps its text.
- `proven_but_unwritten`: a proven error stays live because another sentence of the text, or `HOLD.txt`, stopped the write. Ask them once
  more after this run, from `review-defects` on, as a run `$R-b` with a read of its own and `--only` this list:
  `$PY -c "import json;print(*json.load(open('$RUNS/$R/SUMMARY.json',encoding='utf-8'))['pinned']['proven_but_unwritten'],sep='\n')" > $D/logs/$R-again.txt`

The sampled judge:

    $C judge-export --run-dir $RUNS/$R --handoff $H/$R-j --sample 20 --seed 20261222      # at most `sites` planned
    # ROUND j judge-brief
    $C judge-import --run-dir $RUNS/$R --handoff $H/$R-j           # JUDGE_EXIT=0: passed, go to Write
    #   JUDGE_EXIT=1: take the judge's proven WRONG out, build again with the same N, then Write
    $C judge-drops  --run-dir $RUNS/$R --apply
    $C build        --run-dir $RUNS/$R --first-batch $N

Go to **Write** with `RS="$R"`.

## Write (all three; one writer on lane `p4wc` at a time, the day's backup and drill done)

    RS="$R"; ADD=""; for r in $RS; do ADD="$ADD --add $RUNS/$r/WC4.jsonl"; done      # every run with plan.batches > 0
    PLANS=$($ST --plans-only $ADD)                                        # the chain, the plain WC pilot first
    $G $PLANS             > $D/logs/$R-dry.log 2>&1;      tail -12 $D/logs/$R-dry.log        # WRITE_EXIT=0
    $SLOT --stamp "phase4wc:p4wc-*" -- $G $PLANS --rehearse  > $D/logs/$R-rehearse.log 2>&1; tail -8  $D/logs/$R-rehearse.log   # every open batch rehearsed
    $SLOT --stamp "phase4wc:p4wc-*" -- $G $PLANS --apply --step 100 > $D/logs/$R-apply-1.log 2>&1; tail -8 $D/logs/$R-apply-1.log
    $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-$R-s1.log 2> $L/accept-$R-s1.err; tail -4 $L/accept-$R-s1.log
    $G --accept $L/accept-$R-s1.log                                             # only on "RESULT: 0 deviation(s)"

The dry run prints `every text judged, written on decision O32` for a run of A or B, `sampled judge failed, written on
decision O23` for a C run built after judge-drops. More than 100 sites: the last three lines again (`-2`, `-s2`) until the
dry run says `open batches: 0`. `WRITE_EXIT=5`, a timeout or a lost connection: the outcome is unknown, do not apply
again, count the journal rows of the stamp first (lane-E playbook, W8). A deviation or `STOPPED.json`: stop.
Afterwards the static export and IndexNow as in the lane-E playbook, section 7.
