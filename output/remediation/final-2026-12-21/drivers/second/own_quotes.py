"""own_quotes.py REVIEW_FILE: the own-page findings quote our own text in their detail; the lane takes a finding with a quote as a new question."""
import json,re,sys
p=sys.argv[1]; rows=[json.loads(l) for l in open(p,encoding='utf-8')]; n=0
for r in rows:
    for a,f in r['aspects'].items():
        if not f.get('quote') and (m:=re.search(r"Our own page says: '(.+?)'(?=\s+[A-Z0-9(\"]|\s*$)",f.get('detail',''),re.S)): f['quote']=m[1]; n+=1
open(p,'w',encoding='utf-8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in rows); print('quotes set',n)
