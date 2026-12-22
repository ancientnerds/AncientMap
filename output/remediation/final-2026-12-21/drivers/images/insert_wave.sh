#!/usr/bin/env bash
# W5 to W8 of the INSERT wave (playbook 6.1) for the INSERT run $1. Every production step goes through the write slot.
# Stops at the first step that is not green.
. /c/PythonProjects/AncientMap/output/remediation/final-2026-12-21/drivers/images/env.sh
RUNI=$1; NAME=$(basename "$RUNI"); SLOT="$PY scripts/remediation/write_slot.py --owner images --wait 3600"
step() { echo "== $(date -u +%T) $1"; shift; "$@" 2>&1 | grep -v "Logging configured" | tail -7; [ "${PIPESTATUS[0]}" = 0 ] || { echo "STOP"; exit 1; }; }
for c in "$RUNI"/chunk-[0-9]*; do S=$NAME-${c##*-}
  step "check $c" $PY $IW "$c" --check
  step "rehearse $c" $SLOT --stamp "$S" -- $PY $IW "$c" --rehearse
done
step "transfer rehearsal" $PY $IH transfer --run-dir "$RUNI" --root "$OFFSITE" --rehearse
step "transfer" $SLOT --stamp "$NAME-*" -- $PY $IH transfer --run-dir "$RUNI" --root "$OFFSITE"
for c in "$RUNI"/chunk-[0-9]*; do S=$NAME-${c##*-}
  for a in apply readback rehearse-rollback; do step "$a $c" $SLOT --stamp "$S" -- $PY $IW "$c" --$a; done
done
step "accept" $PY $IH insert-accept --run-dir "$RUNI"
step "served" $PY $IH served --run-dir "$RUNI"
ssh ancientnerds "docker exec ancient_nerds_db psql -U ancient_map -d ancient_map -At -c \"SELECT run_stamp, count(*), count(DISTINCT site_id_ref) FROM remediation_change_log WHERE run_stamp LIKE '$NAME%' GROUP BY 1 ORDER BY 1\""
