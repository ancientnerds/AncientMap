# closeout.sh WAVE CONFIRM: the close-out after the campaign's last content write (GOAL_2026-12-21.md, section 0, point 5).
# WAVE and CONFIRM are two free labels of the card_stats lane (a date, or a date and one letter). It writes the wave, plans the
# confirm wave (it must find nothing), rebuilds the static export, compares the served index and records both proofs in
# CLOSEOUT.json. Stops at the first step that is not clean. The production write goes through write_slot.py.
cd /c/PythonProjects/AncientMap || exit 1; export PYTHONIOENCODING=utf-8
PY="./.venv/Scripts/python.exe -X utf8"; M=scripts/remediation/mechanical; X=output/remediation/final-2026-12-21; O=$X/closeout; mkdir -p $O
WV=$1; CF=$2; HOLD=$M/card_stats_hold.json
cells() { sed -n 's/.*"cells": \([0-9]*\).*/\1/p' "$1" | head -1; }
plan() { $PY $M/card_stats.py --wave $1 --export </dev/null > $O/$1-export.txt 2>&1 || { tail -5 $O/$1-export.txt; exit 1; }
  $PY $M/card_stats.py --wave $1 --write --hold $HOLD </dev/null > $O/$1-write.txt 2>&1 || { tail -8 $O/$1-write.txt; exit 1; }; echo "$1: $(cells $O/$1-write.txt) cell(s)"; }
plan $WV || exit 1
if [ "$(cells $O/$WV-write.txt)" != 0 ]; then
  $PY $M/apply.py --lane card-stats-$WV --check-primitive </dev/null > $O/$WV-primitive.txt 2>&1 || { tail -5 $O/$WV-primitive.txt; exit 1; }
  for s in emit rehearse probe-guards apply verify rehearse-rollback; do
    $PY scripts/remediation/write_slot.py --owner card-stats --wait 3600 --stamp "${WV}_mechanical-card-stats" -- $PY $M/apply.py --lane card-stats-$WV --$s </dev/null > $O/$WV-$s.txt 2>&1 || { echo "STOPPED at $s"; tail -8 $O/$WV-$s.txt | cut -c1-400; exit 1; }
    echo "$s ok"
  done
fi
plan $CF || exit 1; at_cf=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
[ "$(cells $O/$CF-write.txt)" = 0 ] || { echo "STOPPED: the confirm wave still finds cells"; exit 1; }
ssh ancientnerds "docker exec ancient_nerds_api python -m api.services.rebuild_static" </dev/null > $O/rebuild_static.txt 2>&1 || { echo "STOPPED at rebuild_static"; tail -4 $O/rebuild_static.txt; exit 1; }
tail -n 1 $O/rebuild_static.txt | cut -c1-200
scp -q scripts/remediation/static_export_check.py ancientnerds:/tmp/static_export_check.py </dev/null && ssh ancientnerds "docker cp /tmp/static_export_check.py ancient_nerds_api:/tmp/x.py && docker exec ancient_nerds_api python /tmp/x.py --curated" </dev/null > $O/export_check.txt 2>&1; rc=$?
tail -n 6 $O/export_check.txt | cut -c1-300; [ $rc = 0 ] || { echo "STOPPED: export check exit $rc"; exit 1; }
at_ex=$(date -u +%Y-%m-%dT%H:%M:%S+00:00)
printf '{\n "export_check": {"at": "%s", "raw": "%s/export_check.txt"},\n "card_stats_confirm": {"at": "%s", "raw": "%s/%s-write.txt"}\n}\n' "$at_ex" "$O" "$at_cf" "$O" "$CF" > $X/CLOSEOUT.json
cat $X/CLOSEOUT.json; echo CLOSEOUT_OK
