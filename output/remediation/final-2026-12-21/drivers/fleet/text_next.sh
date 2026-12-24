# text_next.sh RUN : next step of a rewriting run (after its writer answered), printed in the form of v3_next.sh
cd /c/PythonProjects/AncientMap; X=output/remediation/final-2026-12-21; PY="./.venv/Scripts/python.exe -X utf8"; Q=$1; H=output/remediation/handoff; c=coherence-$Q
list() { for d in "$@"; do ls $d/*.txt 2>/dev/null; done | sed 's/^output\/remediation\///; s/\.txt$/ 1/'; }
if [ ! -d $H/$Q-v ]; then bash $X/drivers/texts/step_wn.sh $Q verify > C:/tmp/new/$Q-verify.out 2>&1; echo "$Q jobs verify [$(tail -1 C:/tmp/new/$Q-verify.out)]"; list $H/$Q-v-packets
elif [ ! -d $H/$Q-j ]; then bash $X/drivers/texts/step_wn.sh $Q plan > C:/tmp/new/$Q-plan.out 2>&1; $PY $X/drivers/texts/coherence.py build --run output/remediation/wc_runner/runs/$Q --out $H/$c --group 100 </dev/null > C:/tmp/new/$Q-coh.out 2>&1
  $PY -c "import json; s=json.load(open('output/remediation/wc_runner/runs/$Q/SUMMARY.json',encoding='utf8')); print('$Q jobs judge', [s.get('not_planned'), s.get('verdicts')])"; list $H/$Q-j-packets $H/$c
else bash $X/drivers/texts/step_wn.sh $Q judged > C:/tmp/new/$Q-judged.out 2>&1; echo "$Q done [$(tr '\n' ' ' < C:/tmp/new/$Q-judged.out | tail -c 300)] coherence: $(cat $H/$c/part*.json 2>/dev/null | head -c 600)"; fi
