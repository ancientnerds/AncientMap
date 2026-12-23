# start_c.sh RUN SITES.txt: the sentence flow (PLAYBOOK C) for texts with an open finding of the second look, up to the packets of
# its first round (handoff RUN-c1: the letter after the last hyphen picks the packet's template). Read-only on production.
X=output/remediation/final-2026-12-21; cd /c/PythonProjects/AncientMap || exit 1; . $X/drivers/texts/env.sh
Q=$1; LIST=$2; LOG=$D/logs/$Q-start.log; : > $LOG
step() { echo "== $*" >> $LOG; "$@" </dev/null >> $LOG 2>&1 || { echo "STOPPED: $*"; tail -5 $LOG | cut -c1-600; exit 1; }; }
[ -d "$H/$Q-c1" ] && { echo "$Q was exported already"; exit 1; }
step $C read --run-dir $RUNS/$Q
cp "$LIST" $RUNS/$Q/REPLACE.txt
step $PY $D/desc_only.py $RUNS/$Q
step $C review-defects --run-dir $RUNS/$Q --findings $RUNS/$Q/DESC.jsonl --review $X/second/REVIEW.jsonl --only "$LIST" --out $RUNS/$Q/DEFECTS.jsonl
step $C defect-sites --run-dir $RUNS/$Q --defects $RUNS/$Q/DEFECTS.jsonl --out $RUNS/$Q/SITES.txt
step $C export --run-dir $RUNS/$Q --handoff $H/$Q-c1 --sites $RUNS/$Q/SITES.txt --defects $RUNS/$Q/SITES.txt.report.json --limit 2000
cp $RUNS/$Q/SITES.txt $RUNS/$Q/CANDIDATES.txt
step $PY $D/packets.py pages --run $RUNS/$Q --second $X/second
step $PY $D/packets.py build --run $RUNS/$Q --handoff $H/$Q-c1 --group 1
echo "sites $(wc -l < $RUNS/$Q/SITES.txt)"; wc -c $H/$Q-c1-packets/*.txt | awk '{print $1,$2}'
