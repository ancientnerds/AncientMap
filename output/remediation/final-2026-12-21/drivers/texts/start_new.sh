# start_new.sh RUN ALSO.json [REFS.jsonl]: the writing flow (lane WN) for listed sites that have no text yet, up to the packets of the writers
# (handoff RUN-w). ALSO.json: [{"site_id", "reason"}], the reason names the pages. Read-only on production.
X=output/remediation/final-2026-12-21; cd /c/PythonProjects/AncientMap || exit 1; . $X/drivers/texts/env.sh
Q=$1; RUN=$RUNS/$Q; LOG=$D/logs/$Q-start.log; : > $LOG
step() { echo "== $*" >> $LOG; "$@" </dev/null >> $LOG 2>&1 || { echo "STOPPED: $*"; tail -5 $LOG | cut -c1-600; exit 1; }; }
[ -d "$H/$Q-w" ] && { echo "$Q was exported already"; exit 1; }
step $C read --run-dir $RUN
$PY -c "
import json,sys
d=json.load(open(sys.argv[1],encoding='utf-8'))
open(sys.argv[2]+'/NEW.txt','w',newline='\n').write(''.join(r['site_id']+'\n' for r in d))
json.dump({r['site_id']:r['reason'] for r in d},open(sys.argv[2]+'/NOTES.json','w',encoding='utf-8'),ensure_ascii=False)" "$2" $RUN </dev/null || exit 1
step $C export --run-dir $RUN --handoff $H/$Q-w --wn --sites $RUN/NEW.txt
cp $RUN/NEW.txt $RUN/CANDIDATES.txt
step $PY $D/packets.py pages --run $RUN --second $X/second ${3:+--refs $3}
step $PY $D/packets.py build --run $RUN --handoff $H/$Q-w --group 1 --notes $RUN/NOTES.json
echo "sites $(wc -l < $RUN/NEW.txt)"; wc -c $H/$Q-w-packets/*.txt | awk '{print $1,$2}'
