#!/usr/bin/env bash
# apply_lane.sh LANE STAMP : one mechanical lane through its modes, each in the write slot; stops when unclean
cd /c/PythonProjects/AncientMap; PY="./.venv/Scripts/python.exe -X utf8"
for s in emit rehearse probe-guards apply verify rehearse-rollback; do
  $PY scripts/remediation/write_slot.py --owner chain --wait 3600 --stamp "$2" -- $PY scripts/remediation/mechanical/apply.py --lane "$1" --$s; rc=$?
  echo "== $s rc $rc"; [ $rc = 0 ] || exit 1
done
echo "LANE DONE $1"
