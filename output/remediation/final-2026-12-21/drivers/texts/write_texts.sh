# write_texts.sh RUN...: the playbook's section Write for finished runs, end to end: dry run, rehearsal, steps of at
# most 100 sites with an acceptance each, then the closing rows. Stops at the first thing that is not clean.
. output/remediation/final-2026-12-21/drivers/texts/env.sh
R=$(echo "$*" | tr ' ' '+'); ADD=""; for r in "$@"; do ADD="$ADD --add $RUNS/$r/WC4.jsonl"; done
PLANS=$($ST --plans-only $ADD)
$G $PLANS > $D/logs/$R-dry.log 2>&1; tail -n 2 $D/logs/$R-dry.log | cut -c1-260
tail -n 1 $D/logs/$R-dry.log | grep -q "WRITE_EXIT=0" || exit 1
n=1
while ! grep -q "open batches: 0 " $D/logs/$R-dry.log; do
  $SLOT --stamp "phase4wc:p4wc-*" -- $G $PLANS --rehearse > $D/logs/$R-rehearse-$n.log 2>&1
  tail -n 1 $D/logs/$R-rehearse-$n.log | grep -q "WRITE_EXIT=0" || { tail -n 5 $D/logs/$R-rehearse-$n.log | cut -c1-600; exit 1; }
  $SLOT --stamp "phase4wc:p4wc-*" -- $G $PLANS --apply --step 100 > $D/logs/$R-apply-$n.log 2>&1
  tail -n 2 $D/logs/$R-apply-$n.log | cut -c1-90
  tail -n 1 $D/logs/$R-apply-$n.log | grep -q "WRITE_EXIT=0" || exit 1
  $V --plan $M/logs/_write_apply_p4wc/LANE_PLAN.jsonl > $L/accept-$R-s$n.log 2> $L/accept-$R-s$n.err
  tail -n 2 $L/accept-$R-s$n.log | cut -c1-300
  tail -n 4 $L/accept-$R-s$n.log | grep -q "RESULT: 0 deviation" || exit 1
  $G --accept $L/accept-$R-s$n.log 2>&1 | tail -n 2 | cut -c1-200
  $G $PLANS > $D/logs/$R-dry.log 2>&1; echo "dry rc $?"; tail -n 1 $D/logs/$R-dry.log | grep -q "WRITE_EXIT=0" || { echo "STOPPED at the dry run after step $n"; exit 1; }
  n=$((n+1))
done
for r in "$@"; do
  for b in $($PY -c "import json,sys; p=json.load(open('$RUNS/$r/SUMMARY.json',encoding='utf-8'))['plan']; a,z=(int(p[k].split('-')[1]) for k in ('first','last')); print(*range(a,z+1))"); do
    f=$($PY output/remediation/final-2026-12-21/drivers/close_writes.py --stamp phase4wc:p4wc-$b:chunk-0001 --aspect description --by texts 2>/dev/null | $PY -c "import json,sys; d=json.load(sys.stdin); print(d['file'].replace('\\\\\\\\','/') if d['rows'] else '')")
    f=$(echo "$f" | tr '\\' '/'); [ -n "$f" ] && $PY scripts/remediation/goal_status.py close --from "$f" 2>/dev/null | tail -n 1
  done
done
echo "WRITTEN $R"; exit 0
