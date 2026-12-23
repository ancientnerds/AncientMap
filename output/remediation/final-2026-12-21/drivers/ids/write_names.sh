# write_names.sh W : the names wave W of lane D23 (kind clean), names first, then the old names as aliases; stops when unclean
cd /c/PythonProjects/AncientMap; W=$1; PY="./.venv/Scripts/python.exe -X utf8"; A=scripts/remediation/mechanical/apply.py; C=scripts/remediation/gallery_audit/chunk_writer.py
SLOT="$PY scripts/remediation/write_slot.py --owner names --wait 3600"; N=output/remediation/mechanical_names/name-clean/$W; G=output/remediation/final-2026-12-21/drivers/ids/logs/$W-names; mkdir -p $G
step() { local n=$1; shift; "$@" > $G/$n.log 2>&1 </dev/null; rc=$?; echo "$n rc $rc | $(grep -v INFO $G/$n.log | tail -n 1 | cut -c1-200)"; [ $rc = 0 ] || exit 1; }
S="$SLOT --stamp ${W}_mechanical-name-clean --"; T="$SLOT --stamp name-clean-alias-$W-001 --"
for s in emit rehearse probe-guards apply verify rehearse-rollback; do step $s $S $PY $A --lane name-clean-$W --$s; done
for s in check rehearse apply readback rehearse-rollback; do step alias-$s $T $PY $C $N/alias/chunk-001 --$s; done
step record $PY scripts/remediation/identity/run.py --lane names --kind clean verify --wave $W
step result $PY scripts/remediation/identity/run.py --lane names --kind clean result --findings output/remediation/final-2026-12-21/drivers/ids/names-open.jsonl
echo "NAMES DONE $W"
