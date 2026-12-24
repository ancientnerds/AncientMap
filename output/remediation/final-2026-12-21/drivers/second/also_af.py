import json,sys
sys.path[:0]=['scripts/remediation']
import web_store as WS
END=" Keep everything else that is proven. Give each sentence the whole passage as its quote, and cite the page that really holds it."
COOKE='https://stri-apps.si.edu/docs/publications/pdfs/Cooke_GoldanPower03.pdf'
MIN='https://edspace.american.edu/silkroadjournal/wp-content/uploads/sites/984/2017/09/On-the-Chronology-of-the-Noyon.pdf'
BAL='https://en.wikipedia.org/wiki/Ballynahatty,_County_Down'
O=[("658a18d9","Sitio Conte","The text dates the site to AD 450-900 from goldwork and pottery style. Richard Cooke and co-authors (Gold and Power in Ancient Costa Rica, Panama, and Colombia, 2003) give the radiocarbon chronology: the burials belong to cal A.D. 750-950, a span that agrees with Samuel Lothrop's own proposal of 190 years. Date the burials by them; the older date may stand only as the older view. The text is also stiff and abstract ('paradigmatic example', 'critical mortuary evidence'): say plainly what was found.",
 [(COOKE,'Twenty of the 59 graves excavated',200,900),(COOKE,'This pendant was found in Sitio Conte',300,400)],"Dumbarton Oaks, Gold and Power in Ancient Costa Rica, Panama, and Colombia. Richard Cooke and co-authors. "),
("da470f76","Noin-Ula Burial Site","The text gives the span '1st century BCE to 1st century CE' as plain fact. Sergei Miniaev and Julia Elikhina (The Silk Road 7) studied the chronology of these very barrows: the cemeteries were founded no earlier than the end of the first century BC and more likely in the first century AD. Say so in the text, by their names, beside the wider span.",
 [(MIN,'On the basis of the archaeological material and radiocarbon dates the establishment',300,700)],"The Silk Road. Sergei S. Miniaev and Julia Elikhina, On the Chronology of the Noyon uul Barrows. "),
("e0d56737","Giant's Ring","The text gives only the date of the Department for Communities, about 2700 BC. The survey of the townland Ballynahatty puts the passage tomb and the henge around it in the Mid-Neolithic, about 3600-3100 cal BC. Give both datings, each by its source, and let the tomb be the older one as the text already says.",
 [(BAL,'During the Early Neolithic (c.3950',100,900)],"Wikipedia, Ballynahatty, County Down. ")]
full={}
for l in open('output/remediation/final-2026-12-21/own-page-7/SNAPSHOT-1.jsonl',encoding='utf-8'):
    i=json.loads(l)['site_id']; full[i[:8]]=i
c=WS.StoreClient(); also=[]; refs=[]
for s,n,reason,P,head in O:
    pages={}
    for u,key,b,a in P:
        t=WS.read(u,c).text; i=t.index(key); x=t[max(0,i-b):i+a]
        p=pages.setdefault(u,{"url":u,"chars":len(t),"text":head}); p["text"]+=x+" [...] "
    also.append({"site_id":full[s],"reason":reason+END}); refs.append({"site_id":full[s],"articles":[],"pages":list(pages.values())}); print(n,[(p['url'][-40:],len(p['text']),p['text'][:300]) for p in pages.values()])
json.dump(also,open('C:/tmp/lang/also-af.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
open('C:/tmp/lang/refs-af.jsonl','w',encoding='utf-8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in refs)
