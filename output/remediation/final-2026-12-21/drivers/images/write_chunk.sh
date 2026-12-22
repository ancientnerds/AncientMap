# write_chunk.sh RUN_DIR CHUNK : part A's chunk wave, accepted and closed (playbook 6.2, A15 to A16b); stops when unclean
cd /c/PythonProjects/AncientMap; . output/remediation/final-2026-12-21/drivers/images/env.sh; S=$1; K=$S/chunks/$2; N=$(basename $S)
G=$DRV/logs/$N; mkdir -p $G; ST=$N-${2#chunk-}
for s in check rehearse apply readback rehearse-rollback; do
  $PY scripts/remediation/write_slot.py --owner images --wait 3600 --stamp "$ST" -- $PY $CW $K --$s > $G/$2-$s.log 2>&1; rc=$?
  echo "$s rc $rc | $(grep -v INFO $G/$2-$s.log | tail -n 1 | cut -c1-200)"; [ $rc = 0 ] || exit 1
done
$PY $SI accept --run-dir $S --chunk $K > $G/$2-accept.log 2>&1 || { tail -n 12 $G/$2-accept.log; exit 1; }
grep -v INFO $G/$2-accept.log | tail -n 6
$PY $SI review-outcomes --run-dir $S --chunk $K 2>&1 | grep -v INFO | tail -n 12
$PY $R/goal_status.py close --from $S/REVIEW_OUTCOMES.jsonl 2>&1 | grep -v INFO | tail -n 2
echo "CHUNK DONE $N $2"
