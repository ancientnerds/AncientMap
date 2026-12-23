# close_wave.sh STAMP... : closes as fixed what the steps of a fields wave wrote, each aspect only for the sites whose column it wrote
cd /c/PythonProjects/AncientMap; PY="./.venv/Scripts/python.exe -X utf8"; X=output/remediation/final-2026-12-21; T=$(mktemp -d)
for S in "$@"; do
  for pair in "location:lat','lon','geom" "period:period_start" "site_type:site_type" "source_url:source_url" "country:country"; do
    A=${pair%%:*}; COLS=${pair#*:}
    echo "select distinct site_id_ref from remediation_change_log where run_stamp='$S' and column_name in ('$COLS')" | ssh ancientnerds "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -X -A -t" > $T/$A.txt
    [ -s $T/$A.txt ] || continue
    F=$($PY $X/drivers/close_writes.py --stamp $S --aspect $A --sites $(cygpath -m $T/$A.txt) --by fields </dev/null 2>/dev/null | tail -1); echo "$S $A $(wc -l < $T/$A.txt) written | $F"
    F=$(echo "$F" | grep -o 'output[^ "]*jsonl\|C:[^ "]*jsonl' | head -1); [ -n "$F" ] && [ -s "$F" ] && $PY scripts/remediation/goal_status.py close --from "$F" </dev/null 2>&1 | grep -v INFO | tail -1
  done
done
