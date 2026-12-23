# step_c.sh RUN reask|verify|reverify|plan|judged [SNAPSHOT.jsonl]: the steps of a sentence run (PLAYBOOK C) after start_c.sh, each
# between two fleets. reask: import round c1, ask again what was refused (c2). verify: import c2 if there is one, then the second
# reader's packets. reverify: import v, ask again what was refused (v2). plan: build, sampled judge. judged: import it, take its
# WRONG ones out, build again; then write_texts.sh RUN and close_kept.py --run RUN. Read-only on production.
X=output/remediation/final-2026-12-21; cd /c/PythonProjects/AncientMap || exit 1; . $X/drivers/texts/env.sh
Q=$1; S=${3:-$X/pages-3/SNAPSHOT-1.jsonl}; RUN=$RUNS/$Q; LOG=$D/logs/$Q-steps.log
step() { echo "== $*" >> $LOG; "$@" </dev/null > $LOG.last 2>&1; rc=$?; cat $LOG.last >> $LOG; [ $rc = 0 ] || { echo "STOPPED ($rc): $*"; grep -v INFO $LOG.last | tail -4 | cut -c1-700; exit 1; }; }
show() { grep -v INFO $LOG.last | tail -${1:-6} | cut -c1-900; }
packets() { step $PY $D/packets.py build --run $RUN --handoff $H/$Q-$1 --group $2; ls $H/$Q-$1-packets/*.txt | xargs wc -c | awk '{print $1,$2}'; }
again() { echo "== $*" >> $LOG; "$@" </dev/null > $LOG.last 2>&1; rc=$?; cat $LOG.last >> $LOG; [ $rc = 0 ] && return 0; grep -q "$NOTHING" $LOG.last && { echo "nothing to ask again"; return 1; }; echo "STOPPED ($rc)"; show 4; exit 1; }
case $2 in
reask) step $C import --run-dir $RUN --handoff $H/$Q-c1; show; NOTHING="nothing to re-ask"; again $C export-reask --run-dir $RUN --handoff $H/$Q-c2 && packets c2 1;;
verify) [ -d $H/$Q-c2 ] && { step $C import --run-dir $RUN --handoff $H/$Q-c2; show; }
  step $PY $D/packets.py cited --run $RUN --live $S; show 2; step $C verify-export --run-dir $RUN --handoff $H/$Q-v; show; packets v 2;;
reverify) step $C verify-import --run-dir $RUN --handoff $H/$Q-v; show; NOTHING="nothing to verify"; again $C verify-export --run-dir $RUN --handoff $H/$Q-v2 && packets v2 2;;
plan) [ -d $H/$Q-v2 ] && { step $C verify-import --run-dir $RUN --handoff $H/$Q-v2; show; }
  N=$(next_ordinal); echo $N > $RUN/FIRST_BATCH; step $C build --run-dir $RUN --first-batch $N; show 25; step $C judge-export --run-dir $RUN --handoff $H/$Q-j --sample 20 --seed 20261223; show 4; packets j 4;;
judged) echo "== judge-import" >> $LOG; $C judge-import --run-dir $RUN --handoff $H/$Q-j </dev/null > $LOG.last 2>&1; cat $LOG.last >> $LOG; show 8
  grep -q "JUDGE_EXIT=[01]" $LOG.last || exit 1; step $C judge-drops --run-dir $RUN --apply; show 9; step $C build --run-dir $RUN --first-batch $(cat $RUN/FIRST_BATCH); show 1;;
*) echo "unknown step $2"; exit 1;;
esac; exit 0
