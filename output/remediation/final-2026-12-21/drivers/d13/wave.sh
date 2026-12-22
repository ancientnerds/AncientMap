# wave.sh W : the writes of a planned D13 wave (links, names, aliases, chain, verify, hand-offs); stops at the first
# thing that is not clean. The wave and plan-links ran before (each once).
cd /c/PythonProjects/AncientMap; export PYTHONIOENCODING=utf-8
W=$1; PY="./.venv/Scripts/python.exe -X utf8"; I=scripts/remediation/identity; D=output/remediation/final-2026-12-21/drivers/d13
L=output/remediation/final-2026-10-08/identity/retarget; G=$D/logs/$W; mkdir -p $G
SLOT="$PY scripts/remediation/write_slot.py --owner d13 --wait 3600"
run() { n=$1; shift; "$@" > $G/$n.log 2>&1; rc=$?; echo "$n rc $rc | $(grep -v INFO $G/$n.log | tail -n 1 | cut -c1-160)"; [ $rc = 0 ] || { tail -n 12 $G/$n.log | cut -c1-600; exit 1; }; }
SITES=$($PY - $L/waves/$W <<'P'
import json,sys,pathlib
w=pathlib.Path(sys.argv[1]); f=json.loads((w/'WAVE.json').read_text(encoding='utf-8')); s=f['sites']; s=[x if isinstance(x,str) else x['site_id'] for x in s]
k=w/'LINKS_SKIPPED.jsonl'; gone={json.loads(l)['site_id'] for l in open(k,encoding='utf-8') if l.strip()} if k.exists() else set()
print(' '.join(x for x in s if x not in gone))
P
)
SITES=$(echo "$SITES" | tr -d '\r'); echo "sites $(echo $SITES | wc -w)"; [ -n "$SITES" ] || exit 1
for c in check rehearse probe-guards apply verify rehearse-rollback; do run links-$c $SLOT --stamp ${W}_d13-links-001 -- $PY $I/run.py --lane retarget step $c --wave $W; done
run chain-links $PY $I/run.py --lane retarget chain-done --wave $W --stage-name links --stamp ${W}_d13-links-001 --sites $SITES
run plan-names $PY $I/run.py --lane retarget plan-names --wave $W
if [ -s output/remediation/mechanical_names/retarget-name/$W/PLAN.jsonl ] || ! grep -q '"cells": 0' $G/plan-names.log; then
  for s in emit rehearse probe-guards apply verify rehearse-rollback; do run names-$s $SLOT --stamp ${W}_mechanical-retarget-name -- $PY scripts/remediation/mechanical/apply.py --lane retarget-name-$W --$s; done
fi
for C in output/remediation/mechanical_names/retarget-name/$W/alias/chunk-*; do
  [ -d "$C" ] || continue; k=$(basename $C)
  for s in check rehearse apply readback rehearse-rollback; do run alias-$k-$s $SLOT --stamp retarget-name-alias-$W-${k#chunk-} -- $PY scripts/remediation/gallery_audit/chunk_writer.py $C --$s; done
done
run chain-name $PY $I/run.py --lane retarget chain-done --wave $W --stage-name name --stamp ${W}_mechanical-retarget-name --sites $SITES
run chain-alias $PY $I/run.py --lane retarget chain-done --wave $W --stage-name alias --stamp retarget-name-alias-$W-001 --sites $SITES
run verify $PY $I/run.py --lane retarget verify --wave $W
run handoffs $PY $I/run.py --lane retarget handoffs --wave $W
echo "WAVE DONE $W"
