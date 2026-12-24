# start_run.sh LABEL PREVIOUS [EXTRA.jsonl]: a field run (lane wd5s) from the open findings of the second look to the packets of its first round.
# PREVIOUS is the label of the run whose harvest is taken over (hard links). EXTRA: lines {"site_id","reason"} asked besides the list.
# Read-only on production. Prints the packets; then the fleet, `handoff.py import` and the second reader (PLAYBOOK.md).
export L=$1; B=$2; EXTRA=$3; X=output/remediation/final-2026-12-21; cd /c/PythonProjects/AncientMap || exit 1; . $X/drivers/fields/env.sh
FR=$X/second/FIELDS-$L.jsonl; A=$X/drivers/fields/ask_packets.py; LOG=$X/drivers/fields/logs/start-$L.log; mkdir -p $X/drivers/fields/logs; : > $LOG
step() { echo "== $*" >> $LOG; "$@" </dev/null >> $LOG 2>&1 || { echo "STOPPED: $*"; tail -5 $LOG | cut -c1-600; exit 1; }; }
[ -d $HV ] || cp -rl output/remediation/fields/wd5s/harvest-$B $HV || exit 1
step $PY $X/drivers/fields/review_file.py --out $FR
step $PY C:/tmp/new/own_quotes.py $FR
step $PY $F/open_fields.py export --out $P
step $PY $F/harvest.py --root $HV export
step $PY $F/harvest.py --root $HV fetch
step $PY $F/classify.py --root $HV unmapped
FOUND="--review $FR"; [ -n "$REF" ] && FOUND="$FOUND --referent $REF"
step $PY $F/open_fields.py list --out $P $FOUND --to $P/LIST.jsonl
step $PY scripts/remediation/goal_status.py --out $P/OPEN.jsonl
step $PY $X/drivers/fields/only_open.py $P/LIST.jsonl $P/OPEN.jsonl $SITES; tail -n 1 $LOG | cut -c1-2500
[ -n "$ONLY_EXTRA" ] && : > $SITES  # ONLY_EXTRA=1: nothing but the sites of EXTRA
[ -n "$EXTRA" ] && cat "$EXTRA" >> $SITES
step $PY $F/open_fields.py build --out $P --root $HV --sites $SITES $FOUND
step $PY $F/handoff.py copy-hints --run $P --from output/remediation/fields/wd4/ORIGINAL_PERIODS.jsonl
step $PY $F/handoff.py export --run $P --handoff $H-r0 --batch-size 6
step $PY $A pages --run $P --handoff $H-r0 --refs output/remediation/fields/wd5s/2026-12-23d/REFS.jsonl
step $PY $A build --run $P --handoff $H-r0 --group 2
echo "sites $(wc -l < $SITES), left points $(cat $P/LEFT_POINTS.jsonl 2>/dev/null | wc -l)"; wc -c $H-r0-packets/*.txt | awk '{print $1,$2}'
