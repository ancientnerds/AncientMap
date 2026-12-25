# write_aliases.sh W : the old names of the sites renamed by wave W become alias rows (chunk writer): plan, check, rehearse, apply, read back, rollback rehearsal
cd /c/PythonProjects/AncientMap; W=$1; PY="./.venv/Scripts/python.exe -X utf8"; O=output/remediation/final-2026-12-21/owner-yes; G=$O/logs/$W-names; mkdir -p $G
C=scripts/remediation/gallery_audit/chunk_writer.py; N=output/remediation/mechanical_names/name-clean/$W/alias/chunk-001
$PY $O/aliases.py $W > $G/alias-plan.log 2>&1 || { tail -3 $G/alias-plan.log; exit 1; }
for s in check rehearse apply readback rehearse-rollback; do
  $PY scripts/remediation/write_slot.py --owner owner-yes --wait 3600 --stamp name-clean-alias-$W-001 -- $PY $C $N --$s > $G/alias-$s.log 2>&1 </dev/null; rc=$?
  echo "alias-$s rc $rc | $(grep -v INFO $G/alias-$s.log | grep . | tail -n 1 | cut -c1-160)"; [ $rc = 0 ] || exit 1; done
echo "ALIASES DONE $W"
