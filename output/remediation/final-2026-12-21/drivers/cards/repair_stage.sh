# repair_stage.sh RUN STAGE [SIZE]: export one stage of a card repair run and write each batch's brief for the fleet
# (briefs-2026-12-23/<run>-<batch>.txt). Prints the batches as the fleet's list.
cd /c/PythonProjects/AncientMap || exit 1; set -o pipefail; R=$1; S=$2; N=${3:-20}; PY="./.venv/Scripts/python.exe -X utf8"
RUN=output/remediation/teaser/runs/$R; B=output/remediation/handoff/briefs-2026-12-23
$PY scripts/remediation/teaser/repair.py export --run "$RUN" --stage "$S" --batch-size "$N" </dev/null 2>/dev/null | tail -n 1 > "/tmp/$R-$S.json" || { echo "export refused"; exit 1; }
cat "/tmp/$R-$S.json"
for b in $($PY -c "import json,sys; print(*json.load(sys.stdin)['batches'])" < "/tmp/$R-$S.json"); do
  $PY scripts/remediation/teaser/repair.py brief --run "$RUN" --batch-id "$b" </dev/null 2>/dev/null > "$B/$R-$b.txt" || { echo "brief $b refused"; exit 1; }
  echo "briefs-2026-12-23/$R-$b ($(wc -c < "$B/$R-$b.txt"))"
done
