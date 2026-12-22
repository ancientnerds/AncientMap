#!/usr/bin/env bash
# Phase C (C3 to C9) of the insert of the 37 sites; run it through write_slot.py. Stops at the first step that is not green.
cd /c/PythonProjects/AncientMap || exit 1
I="./.venv/Scripts/python.exe -X utf8 scripts/remediation/insert_site/run.py"; RUN=d57-2026-11-05
for s in rehearse probe-guards apply readback rehearse-rollback accept; do
  echo "$(date -u +%TZ) $s"; $I $s --run $RUN --step 1; rc=$?; echo "exit=$rc"
  [ $rc = 0 ] || exit $rc
done
ssh ancientnerds "docker exec ancient_nerds_db psql -U ancient_map -d ancient_map -At -c \"SELECT run_stamp, count(*), count(DISTINCT site_id_ref) FROM remediation_change_log WHERE run_stamp LIKE 'd57-2026-11-05_insert-site-s001%' GROUP BY 1\""
