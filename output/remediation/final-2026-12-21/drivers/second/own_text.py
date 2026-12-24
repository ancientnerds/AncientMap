import json,re
X='output/remediation/final-2026-12-21/'
S={}
for l in open(X+'spot-4/SNAPSHOT-1.jsonl',encoding='utf8'):
    d=json.loads(l); S[d['site_id'][:8]]=d
W={ # site: words of our own page that name an earlier start of the site itself
'0b15deb1':'Settled before 250 BC','1e7ec452':'occupation from about the 1st century BCE','10704e44':'founded the city as a colony in the 6th or 5th century BC','14ca23b2':'pre-Roman oppidum there, which lasted from the late Bronze Age',
'10be8151':'buried their dead there in the Iron Age','e64b6d10':'occupation as early as the Late Preclassic','79d3bea7':'first occupied during the Late Iron Age','7d39dd8c':'Neolithic remains dating to 3360 BC',
'7ec11470':'populated at least starting from the Eneolithic','4e9fb2b3':'settlement here in the Nordic Bronze Age','31203a3c':'as far back as the Preclassic Period','f31b4aea':'human habitation spanning from the Paleolithic',
'a9f3224a':'occupied from the Late Mesolithic','f57509f6':'originally settled by the Eravisci','e7ad39e0':'late Iron Age and Romano-British period','582777a5':'dated to between 800BC and 43AD',
'74cdba2f':'Inhabited since the Bronze Age','4df0cef0':'occupation spanning from the Chalcolithic','033b359c':'the earlier Celtic fort','424eed88':'hot springs used since the Neolithic'}
out=[]
for s,w in W.items():
    d=S[s]; t=re.sub(r"\s*\[\d+\]","",(d['description'] or ''))+' '+(d['card'] or '')
    toks=w.split(); assert sum(x.strip('.,') in t for x in toks)>=len(toks)-1,(s,w,d['name'])
    q=next((x.strip() for x in re.split(r'(?<=[.])\s+',t) if sum(y in x for y in toks)>=len(toks)-1),'')
    out.append({"site_id":d['site_id'],"aspect":"period","claim":f"{d['band']} (start {d['period_start']})","result":"unclear","url":d['source_url'],"quote":"","detail":f"Our own page says of the site itself: '{q[:260]}' That lies before the band shown. Which start of the site do the sources give? The start is the first occupation of the site itself, not of the wider area."})
open(X+'own-text-1/web/k01.jsonl','w',encoding='utf8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in out); print(len(out))
for r in out: print(S[r['site_id'][:8]]['name'],'|',r['claim'],'|',r['detail'][40:220])
