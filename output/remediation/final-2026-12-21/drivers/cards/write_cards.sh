# write_cards.sh RUN: the write of a finished card run, end to end (docs/procedures/CARD_DESCRIPTIONS.md 5.4):
# steps of at most 100 sites, provenance lane then card lane, both undo rehearsals, the acceptance.
# Stops at the first thing that is not clean.
cd /c/PythonProjects/AncientMap; export PYTHONIOENCODING=utf-8
PY="./.venv/Scripts/python.exe -X utf8"; M=scripts/remediation/mechanical; R=$1
T=output/remediation/mechanical_teaser; LOG=output/remediation/final-2026-12-21/drivers/cards/logs; mkdir -p $LOG
while :; do
  N=$(( $(wc -l < $T/STEPS.jsonl) + 1 )); S=s$(printf %03d $N)
  [ -f $T/$S/PLAN.md ] && ! [ -f $T/ACCEPTED/step-$(printf %03d $N).json ] && { echo "STOPPED: $S is planned already"; exit 1; }
  $PY $M/teaser.py plan --run $R --step $N > $LOG/$S-plan.log 2>&1; rc=$?
  tail -n 3 $LOG/$S-plan.log | cut -c1-300
  [ $rc = 0 ] || { grep -q "every outcome is planned" $LOG/$S-plan.log && { echo "WRITTEN $R"; exit 0; }; exit 1; }
  for L in prov card; do
    cells=$(wc -l < $T/$S/$L/PLAN.jsonl 2>/dev/null || echo 0); echo "$S $L cells $cells"
    [ "$cells" -gt 0 ] || continue
    for s in emit rehearse probe-guards apply verify; do
      $PY scripts/remediation/write_slot.py --owner cards --wait 3600 --stamp "wb-teaser-$L-$S" -- $PY $M/apply.py --lane teaser-$L-$S --$s > $LOG/$S-$L-$s.log 2>&1 || { echo "STOPPED at $S $L $s"; tail -n 8 $LOG/$S-$L-$s.log | cut -c1-500; exit 1; }
    done
  done
  for L in card prov; do
    [ "$(wc -l < $T/$S/$L/PLAN.jsonl 2>/dev/null || echo 0)" -gt 0 ] || continue
    $PY scripts/remediation/write_slot.py --owner cards --wait 3600 --stamp "wb-teaser-$L-$S" -- $PY $M/apply.py --lane teaser-$L-$S --rehearse-rollback > $LOG/$S-$L-undo.log 2>&1 || { echo "STOPPED at $S $L undo"; tail -n 8 $LOG/$S-$L-undo.log; exit 1; }
  done
  $PY $M/teaser.py accept --step $N > $LOG/$S-accept.log 2>&1; tail -n 2 $LOG/$S-accept.log
  grep -q "RESULT: 0 deviation" $LOG/$S-accept.log || exit 1
  f=$($PY output/remediation/final-2026-12-21/drivers/close_writes.py --stamp wb-teaser-card-$S --aspect card --by cards 2>/dev/null | $PY -c "import json,sys; d=json.load(sys.stdin); print(d['file'].replace(chr(92),'/') if d['rows'] else '')" 2>/dev/null | tr -d '\r')
  [ -n "$f" ] && $PY scripts/remediation/goal_status.py close --from "$f" 2>/dev/null | tail -n 1
done
