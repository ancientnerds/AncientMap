# v3_start.sh RUN IDS_FILE: start a version-3 card run for these sites (full ids), findings = their latest card rows in REVIEW
cd /c/PythonProjects/AncientMap; X=output/remediation/final-2026-12-21; PY="./.venv/Scripts/python.exe -X utf8"; N=$1; R=output/remediation/teaser/runs/$N
$PY - "$2" "C:/tmp/lang/$N-findings.jsonl" <<'P'
import json,sys
X='output/remediation/final-2026-12-21'
ids=set(open(sys.argv[1]).read().split()); last={}
for p in ('/review/REVIEW.jsonl','/second/REVIEW.jsonl'):
    for l in open(X+p,encoding='utf8'):
        r=json.loads(l)
        if r['site_id'] in ids and 'card' in r['aspects'] and r['aspects']['card'].get('status')!='ok': last[r['site_id']]=r
print(len(ids),'sites',len(last),'with findings; without:',[i[:8] for i in ids-set(last)])
open(sys.argv[2],'w',encoding='utf8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in last.values() if r.get('card') is not None)
P
$PY scripts/remediation/teaser/run.py select --run $R --contract shorts-v1 --sites $2 --findings C:/tmp/lang/$N-findings.jsonl </dev/null 2>&1 | tail -n 1 | cut -c1-500
$PY scripts/remediation/teaser/run.py economy --run $R --decision D131 </dev/null 2>&1 | tail -n 1 | cut -c1-300
bash C:/tmp/new/v3_next.sh $N 2>&1 | tail -n 4 | cut -c1-500
