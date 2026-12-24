# rep_next.sh RUN : one step of a card repair run in the same form as v3_next.sh prints it
cd /c/PythonProjects/AncientMap; export X=output/remediation/final-2026-12-21; PY="./.venv/Scripts/python.exe -X utf8"; T=output/remediation/teaser/runs; N=$1; did=""
for s in repair check verify; do [ -d output/remediation/handoff/$N-${s}1 ] && did="$did $($PY scripts/remediation/teaser/repair.py import --run $T/$N --stage $s </dev/null 2>&1 | tail -1 | cut -c1-160)"; done
jobs=$(for s in repair check verify; do bash $X/drivers/cards/repair_stage.sh $N $s 25 2>/dev/null | grep "^briefs" | sed 's/^/handoff\//; s/ (.*//; s/$/ 1/'; done)
if [ -n "$jobs" ]; then echo "$N jobs [$did]"; echo "$jobs"; else echo "$N done [$did] $($PY scripts/remediation/teaser/repair.py outcomes --run $T/$N </dev/null 2>&1 | tail -1 | cut -c1-300)"; fi
