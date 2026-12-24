cd /c/PythonProjects/AncientMap; export X=output/remediation/final-2026-12-21; PY="./.venv/Scripts/python.exe -X utf8"
for v in "$@"; do $PY $X/drivers/cards/card_step.py $v </dev/null 2>&1 | tail -n 1 | $PY -c "
import json,sys
d=json.loads(sys.stdin.read()); print(d['run'],d['status'],d.get('stage'),[x[:200] for x in d['did']])
for j in d['jobs']: print(j['brief_file'].split('output/remediation/')[1][:-4], j['open'])"; done
