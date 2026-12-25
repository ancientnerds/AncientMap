# write_values.sh W : the owner lane's wave W (planned already): emit, rehearse, guards, apply, verify, rollback rehearsal, landed check; stops when unclean
cd /c/PythonProjects/AncientMap; W=$1; PY="./.venv/Scripts/python.exe -X utf8"; A="$PY scripts/remediation/mechanical/apply.py --lane owner-values-$W"
SLOT="$PY scripts/remediation/write_slot.py --owner owner-yes --wait 3600 --stamp ${W}_mechanical-owner-values --"; G=output/remediation/final-2026-12-21/owner-yes/logs/$W; mkdir -p $G
step() { local n=$1; shift; "$@" > $G/$n.log 2>&1 </dev/null; rc=$?; echo "$n rc $rc | $(grep -v INFO $G/$n.log | tail -n 1 | cut -c1-200)"; [ $rc = 0 ] || exit 1; }
step emit $A --emit
for s in rehearse probe-guards apply verify rehearse-rollback; do step $s $SLOT $A --$s; done
step landed $PY scripts/remediation/mechanical/owner_values.py verify --wave $W
echo "VALUES DONE $W"
