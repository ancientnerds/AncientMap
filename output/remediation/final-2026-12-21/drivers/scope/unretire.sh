# unretire.sh W : plan the un-retire wave W on a fresh export, stop when it holds a site that is no staged D57 site,
# then write it through the lane's own steps.
cd /c/PythonProjects/AncientMap; export PYTHONIOENCODING=utf-8; W=$1; PY="./.venv/Scripts/python.exe -X utf8"
U=scripts/remediation/mechanical/scope_unretire.py; D=output/remediation/mechanical_scope_unretire/$W
$PY $U export </dev/null 2>&1 | tail -n 3; $PY $U write --wave "$W" </dev/null 2>&1 | tail -n 30 | tee /tmp/unretire-$W.txt
$PY - "$D" <<'P' || exit 1
import json, sys
from pathlib import Path
rows = [json.loads(x) for x in (Path(sys.argv[1]) / "PLAN.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
reasons = [r for r in rows if r.get("column", r.get("column_name")) == "scope_reason"]
sites = {r.get("site_id", r.get("pk")) for r in rows}
bad = [r for r in reasons if "D57 new site" not in str(r.get("new", r.get("new_value")))]
print(json.dumps({"sites": len(sites), "cells": len(rows), "not_d57": len(bad), "keys": sorted(rows[0])}))
sys.exit(1 if bad or len(reasons) != len(sites) or not sites else 0)
P
exec bash output/remediation/final-2026-12-21/drivers/chain/apply_lane.sh scope-unretire-$W ${W}_mechanical-scope-unretire
