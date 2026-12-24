import json,sys
sys.path[:0]=['scripts/remediation']
import web_store as WS
END=" Keep everything else that is proven. Give each sentence the whole passage as its quote, and cite the page that really holds it."
S='https://dais.sanu.ac.rs/bitstream/id/75625/bitstream_75625.pdf'; B='https://eprints.bournemouth.ac.uk/33623/3/text%20eng_mvl_v2_revised.pdf'
sid='2c2eaf7a-0c07-460c-8893-9a0443f8f9d4'
O=[(sid[:8],"Ljuljaci","The record is dated from about 2000 BC, but the text speaks only of the Krcevine mounds of the 5th to 3rd centuries BC. Ljuljaci is first of all a Bronze Age settlement: M. Bogdanovic's monograph of 1986 is titled 'Ljuljaci. A Settlement of the Proto-Vatin and Vatin Cultures', radiocarbon dates put amphorae from the site in the first half of the second millennium BC, and its oldest horizon counts as the beginning of the Middle Bronze Age in the Central Balkans. Open with what Ljuljaci is, tell the settlement from these pages first, then the mounds as the later graves, by Tasic's account.",
 [(S,'To further support this conclusion, we could mention the amphorae from the Ljuljaci',300,420,"Ars Praehistorica (Institute for Balkan Studies, Serbian Academy of Sciences and Arts). "),(S,'Богдановић, М. 1986',0,230,""),(B,'These estimates are older than dates from the oldest horizon at the site of Ljuljaci',250,450,"Absolute dating of Copper and Early Bronze Age levels on the eponymous archaeological site Bubanj (A. Bulatovic and M. Vander Linden, Radiocarbon 59, 2017). ")])]
c=WS.StoreClient(); also=[]; refs=[]
for s,n,reason,P in O:
    pages={}
    for u,key,b,a,head in P:
        t=WS.read(u,c).text; i=t.index(key); x=t[max(0,i-b):i+a]
        p=pages.setdefault(u,{"url":u,"chars":len(t),"text":""}); p["text"]+=head+x+" [...] "
    also.append({"site_id":sid,"reason":reason+END}); refs.append({"site_id":sid,"articles":[],"pages":list(pages.values())}); print(n,[(p['url'][-40:],p['text']) for p in pages.values()])
json.dump(also,open('C:/tmp/lang/also-ah.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
open('C:/tmp/lang/refs-ah.jsonl','w',encoding='utf-8',newline='\n').writelines(json.dumps(r,ensure_ascii=False)+'\n' for r in refs)
