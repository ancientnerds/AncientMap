import sys,json
sys.path[:0]=['scripts/remediation']
import web_store as WS
c=WS.StoreClient(); out={}
for u in sys.argv[2:]:
    try: t=WS.read(u,c).text
    except Exception as e: print(u,'ERR',repr(e)[:200]); continue
    out[u]=t; print(u,len(t))
json.dump(out,open(sys.argv[1],'w',encoding='utf-8'),ensure_ascii=False)
