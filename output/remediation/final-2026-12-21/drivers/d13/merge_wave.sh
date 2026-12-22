# merge_wave.sh W : the two lanes of a planned merge wave (dup_merge.py waves and plan-move ran before); each step in the
# slot, stops at the first thing that is not clean
cd /c/PythonProjects/AncientMap; export PYTHONIOENCODING=utf-8
W=$1; PY="./.venv/Scripts/python.exe -X utf8"; M=scripts/remediation/mechanical; G=output/remediation/final-2026-12-21/drivers/d13/logs/merge-$W; mkdir -p $G
SLOT="$PY scripts/remediation/write_slot.py --owner merge --wait 3600"
run() { n=$1; shift; "$@" > $G/$n.log 2>&1; rc=$?; echo "$n rc $rc | $(grep -v INFO $G/$n.log | tail -n 1 | cut -c1-180)"; [ $rc = 0 ] || { tail -n 12 $G/$n.log | cut -c1-600; exit 1; }; }
lane() { k=$1; for s in emit rehearse probe-guards; do run $k-$s $SLOT --stamp ${W}_mechanical-dup-merge-$k -- $PY $M/apply.py --lane dup-merge-$k-$W --$s; done
  [ $k = move ] && run files-copy $SLOT --stamp ${W}_mechanical-dup-merge-move -- $PY $M/dup_merge.py files --wave $W --copy
  for s in apply verify rehearse-rollback; do run $k-$s $SLOT --stamp ${W}_mechanical-dup-merge-$k -- $PY $M/apply.py --lane dup-merge-$k-$W --$s; done; }
lane move
run files-served $PY $M/dup_merge.py files --wave $W --served
run plan-retire $PY $M/dup_merge.py plan-retire --wave $W --write
tail -n 14 $G/plan-retire.log
lane retire
echo "MERGED $W"
