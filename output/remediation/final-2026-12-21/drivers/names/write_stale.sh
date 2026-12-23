# write_stale.sh RUN PARTS : the steps RUN-1 .. RUN-PARTS of stale_names.py, one after the other; stops when unclean
cd /c/PythonProjects/AncientMap; R=$1; PY="./.venv/Scripts/python.exe -X utf8"; T=output/remediation/final-2026-12-21/drivers/names/stale_names.py
G=output/remediation/final-2026-12-21/drivers/names/logs; mkdir -p $G
for k in $(seq 1 "$2"); do
  for s in rehearse apply verify rehearse-rollback; do
    $PY scripts/remediation/write_slot.py --owner names --wait 3600 --stamp "stale-names-$R-$k" -- $PY $T $s --run output/remediation/final-2026-12-21/names/$R-$k > $G/$R-$k-$s.log 2>&1 </dev/null; rc=$?
    echo "$R-$k $s rc $rc | $(grep -v INFO $G/$R-$k-$s.log | tail -n 1 | cut -c1-200)"; [ $rc = 0 ] || exit 1
  done
done
echo "STALE NAMES DONE $R"
