import json,glob,sys
exec(open('C:/tmp/lang/own_show.py',encoding='utf-8').read().split("want=")[0].replace("print(","(lambda *a:None)("))
sure,asp=sys.argv[1],sys.argv[2].split(',')
for r in rows:
    d=S[r['site_id']]; o=(last.get((r['site_id'],r['aspect'])) or {}).get('outcome')
    if r['aspect'] in asp and r.get('sure')==sure and 'counts by its beginning' not in r['detail'] and 'counts from about 800' not in r['detail']:
        print(f"{r['site_id'][:8]} {d['name'][:40]} [{(d['country'] or '')[:12]}|{d['band']}] {o or '-'} :: {r['own_words'][:110]} -> {r['detail'][:170]}")
