cd /c/PythonProjects/AncientMap || return 1
export PYTHONIOENCODING=utf-8
PY="./.venv/Scripts/python.exe -X utf8"
F=scripts/remediation/fields
OH=scripts/remediation/opus_handoff.py
L=${L:-2026-12-22}
P=output/remediation/fields/wd5s/$L
HV=output/remediation/fields/wd5s/harvest-$L
H=output/remediation/handoff/fields-wd5s-$L
SITES=output/remediation/fields/wd5s/SITES-$L.jsonl
REVIEW=output/remediation/final-2026-12-21/review/REVIEW.jsonl
REF=$(ls output/remediation/final-2026-10-08/identity/retarget/waves/*/HANDOFF_POINT_TYPE.jsonl 2>/dev/null)
FOUND="--review $REVIEW"; [ -n "$REF" ] && FOUND="$FOUND --referent $REF"
SLOT="$PY scripts/remediation/write_slot.py --owner fields --wait 3600"
mkdir -p $P
