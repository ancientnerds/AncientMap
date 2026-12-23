# page_import.sh: takes the findings of every finished page-check packet that was not taken yet into the second look (spot_findings.py),
# range by range; IMPORTED.txt of the run names the packets already in. Nothing is written to production.
cd /c/PythonProjects/AncientMap || exit 1; X=output/remediation/final-2026-12-21; PY="./.venv/Scripts/python.exe -X utf8"; S=$X/drivers/second; R=$X/pages-1
touch $R/IMPORTED.txt
$PY $S/page_check.py status --run $R </dev/null 2>/dev/null | tail -n 1 > $R/STATUS.json
$PY -c "
import json
r='$R/'; out=set(json.load(open(r+'STATUS.json',encoding='utf-8'))['missing']); had=set(open(r+'IMPORTED.txt').read().split())
got=[int(json.loads(l)['packet'][1:]) for l in open(r+'PACKETS.jsonl',encoding='utf-8')]
todo=sorted(n for n in set(got) if f'p{n:03d}' not in out|had); runs=[]
for n in todo:
    if runs and runs[-1][1]==n-1: runs[-1][1]=n
    else: runs.append([n,n])
print('\n'.join(f'p{a:03d} p{b:03d}' for a,b in runs))" | tr -d '\r' > $R/TODO.txt
while read -r a b; do [ -n "$a" ] || continue
  line=$($PY $S/spot_findings.py --spot $R --run $X/second --unclear --take name site_type --open-only --packets $a $b </dev/null 2>&1 | grep -v INFO | tail -n 1 | cut -c1-330)
  case "$line" in '{"sites"'*) $PY -c "print('\n'.join(f'p{n:03d}' for n in range(int('$a'[1:]),int('$b'[1:])+1)))" | tr -d '\r' >> $R/IMPORTED.txt; echo "$a $b $line";; *) echo "STOPPED at $a $b: $line"; exit 1;; esac
done < $R/TODO.txt
$PY -c "import json; d=json.load(open('$R/STATUS.json',encoding='utf-8')); print({k:v for k,v in d.items() if k!='missing'}, 'still out:', len(d['missing']))"
