# page_batch.sh: packets of 20 for every site whose pages are fetched and that no packet holds yet; prints the fleet's batch list.
cd /c/PythonProjects/AncientMap || exit 1; X=output/remediation/final-2026-12-21; PY="./.venv/Scripts/python.exe -X utf8"; S=$X/drivers/second
J=$($PY $S/page_next.py $X/pages-1 $X/pages-1/NEXT.txt ${1:-20}); echo "$J"
N=$(echo "$J" | $PY -c "import json,sys; d=json.load(sys.stdin); print(d['next_packet'] if d['sites'] else '')" | tr -d '\r'); [ -n "$N" ] || exit 0
$PY $S/page_check.py build --run $X/pages-1 --snapshot $X/cards-h1/SNAPSHOT-1.jsonl --sites $X/pages-1/NEXT.txt --out output/remediation/handoff/pages-1-packets --first $N --size 20 </dev/null 2>/dev/null |
  tail -n 1 | $PY -c "import json,sys; d=json.load(sys.stdin); print(json.dumps(['pages-1-packets/'+p[0] for p in d['packets']])); print('largest', max(p[2] for p in d['packets']))"
