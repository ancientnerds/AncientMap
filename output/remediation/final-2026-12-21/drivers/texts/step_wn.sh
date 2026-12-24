# step_wn.sh RUN verify|plan|judged|repair [SNAPSHOT.jsonl]: the steps of a rewriting run (PLAYBOOK B) after start_wn.sh, each between
# two fleets. verify: import the texts, the second reader's packets. plan: import its answers, build, the judge's packets. judged:
# import the judge, take out what it refused, build again. repair AFTER: a run RUN-r1 for what verify or judge refused (its packets
# end on -w, then step_wn.sh RUN-r1 verify ...). Then write_texts.sh RUN [RUN-r1]. Read-only on production.
X=output/remediation/final-2026-12-21; cd /c/PythonProjects/AncientMap || exit 1; . $X/drivers/texts/env.sh
Q=$1; S=$X/lang-1/SNAPSHOT-1.jsonl; RUN=$RUNS/$Q; LOG=$D/logs/$Q-steps.log
step() { echo "== $*" >> $LOG; "$@" </dev/null > $LOG.last 2>&1; rc=$?; cat $LOG.last >> $LOG; [ $rc = 0 ] || { echo "STOPPED ($rc): $*"; grep -v INFO $LOG.last | tail -4 | cut -c1-700; exit 1; }; }
show() { grep -v INFO $LOG.last | tail -${1:-6} | cut -c1-900; }
packets() { step $PY $D/packets.py build --run $RUN --handoff $H/$Q-$1 --group $2; ls $H/$Q-$1-packets/*.txt | xargs wc -c | awk '{print $1,$2}'; }
case $2 in
verify) step $C import --run-dir $RUN --handoff $H/$Q-w; show; step $PY $D/cand.py $RUN; step $PY $D/packets.py cited --run $RUN --live $S; show 1
  step $C verify-export --run-dir $RUN --handoff $H/$Q-v; show 4; packets v 1;;
plan) step $C verify-import --run-dir $RUN --handoff $H/$Q-v; show
  # two runs that plan at the same time took the same batch numbers once (24.12., c-r1 and d-r1): one after the other
  until mkdir $RUNS/.planning 2>/dev/null; do sleep 2; done; trap 'rmdir $RUNS/.planning' EXIT
  [ -f $RUN/FIRST_BATCH ] || next_ordinal > $RUN/FIRST_BATCH
  step $C build --run-dir $RUN --first-batch $(cat $RUN/FIRST_BATCH); show 22; rmdir $RUNS/.planning; trap - EXIT; step $C judge-export --run-dir $RUN --handoff $H/$Q-j; show 3; packets j 4;;
judged) echo "== judge-import" >> $LOG; $C judge-import --run-dir $RUN --handoff $H/$Q-j </dev/null > $LOG.last 2>&1; cat $LOG.last >> $LOG; show 8
  grep -q "JUDGE_EXIT=[01]" $LOG.last || exit 1; step $C judge-drops --run-dir $RUN --apply; show 9; step $C build --run-dir $RUN --first-batch $(cat $RUN/FIRST_BATCH); show 1;;
repair) N=$RUNS/$Q-r1; step $C revise-export --run-dir $N --handoff $H/$Q-r1-w --from $RUN --after ${3:-verify}; show 4; cp $RUN/PACKET_PAGES.jsonl $N/
  step $PY $D/packets.py build --run $N --handoff $H/$Q-r1-w --group 1; ls $H/$Q-r1-w-packets/*.txt | xargs wc -c | awk '{print $1,$2}';;
*) echo "unknown step $2"; exit 1;;
esac; exit 0
