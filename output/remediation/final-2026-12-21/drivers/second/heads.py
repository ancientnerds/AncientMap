import json,sys,re,glob
sys.path[:0]=['scripts/remediation']
import web_store as WS
import unicodedata
def U(s): return ''.join(x for x in unicodedata.normalize('NFKD',s.replace('đ','d').replace('ł','l').replace('ı','i').replace('ø','o')) if not unicodedata.combining(x))
c=WS.StoreClient(); seen=set(); n=0
for f in sorted(glob.glob('C:/tmp/lang/refs-*.jsonl')):
    for l in open(f,encoding='utf-8'):
        r=json.loads(l)
        for p in r.get('pages',[]):
            t=p['text']; u=p['url']
            try: page=WS.read(u,c).text
            except Exception as e: print('NOTREAD',f[-14:],r['site_id'][:8],u[:90],type(e).__name__); continue
            n+=1; P=U(page).lower(); P2=re.sub(r'\s+',' ',P)
            for part in t.split(' [...] '):
                # the words the coordinator put before the passage: up to where the passage begins in the page
                q=re.sub(r'\s+',' ',U(part)).strip().lower()
                k=0
                while k<min(len(q),600) and q[k:k+40] not in P2: k+=1
                head=U(part)[:k] if k<min(len(q),600) else U(part)[:200]+' <<no match'
                miss=[w for w in re.findall(r"[A-Z][a-z]{3,}(?:-[A-Z][a-z]+)?",head) if w.lower() not in P2]
                if miss: print(f[-14:],r['site_id'][:8],u[:80],'|',head[:260],'| not on page:',miss)
print('pages',n)
