# start_wn.sh RUN ALSO.json [REFS.jsonl]: the rewriting flow (PLAYBOOK B, lane WN) for the listed texts, up to the packets of the writers
# (handoff RUN-w). ALSO.json: [{"site_id", "reason"}]. Read-only on production.
X=output/remediation/final-2026-12-21; cd /c/PythonProjects/AncientMap || exit 1; . $X/drivers/texts/env.sh
Q=$1; RUN=$RUNS/$Q; LOG=$D/logs/$Q-start.log; : > $LOG
step() { echo "== $*" >> $LOG; "$@" </dev/null >> $LOG 2>&1 || { echo "STOPPED: $*"; tail -5 $LOG | cut -c1-600; exit 1; }; }
[ -d "$H/$Q-w" ] && { echo "$Q was exported already"; exit 1; }
step $C read --run-dir $RUN
step $PY $D/replace_after_drop.py --run $RUN --also "$2"
step $PY $D/desc_only.py $RUN
step $C leads --run-dir $RUN --runs-root $RUNS --findings $RUN/DESC.jsonl --out $RUN/LEADS.jsonl
step $C export --run-dir $RUN --handoff $H/$Q-w --wn --sites $RUN/REPLACE.txt --replace $RUN/REPLACE.txt.reasons.jsonl --leads $RUN/LEADS.jsonl
cp $RUN/REPLACE.txt $RUN/CANDIDATES.txt
step $PY $D/packets.py pages --run $RUN --second $X/second ${3:+--refs $3}
step $PY $D/packets.py cited --run $RUN --live $X/lang-1/SNAPSHOT-1.jsonl
step $PY $D/packets.py build --run $RUN --handoff $H/$Q-w --group 1
echo "sites $(wc -l < $RUN/REPLACE.txt)"; wc -c $H/$Q-w-packets/*.txt | awk '{print $1,$2}'
