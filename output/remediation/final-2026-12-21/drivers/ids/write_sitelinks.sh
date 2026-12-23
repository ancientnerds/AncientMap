# write_sitelinks.sh W : the link step of wave W that sitelinks.py planned; stops when unclean
cd /c/PythonProjects/AncientMap; W=$1; PY="./.venv/Scripts/python.exe -X utf8"; R="$PY scripts/remediation/identity/run.py --lane ids"
SLOT="$PY scripts/remediation/write_slot.py --owner ids --wait 3600 --stamp ${W}_ids-links-001 --"; G=output/remediation/final-2026-12-21/drivers/ids/logs/$W-ids; mkdir -p $G
step() { local n=$1; shift; "$@" > $G/$n.log 2>&1 </dev/null; rc=$?; echo "$n rc $rc | $(grep -v INFO $G/$n.log | tail -n 1 | cut -c1-200)"; [ $rc = 0 ] || exit 1; }
step check $R step check --wave $W
for s in rehearse probe-guards apply verify rehearse-rollback; do step $s $SLOT $R step $s --wave $W; done
echo "SITELINKS DONE $W"
