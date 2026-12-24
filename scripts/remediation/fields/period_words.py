"""Period names of other languages, and the band a period word writes (lane wd5, D136 and D137).

`pipeline.periods` holds English names. A register in Spanish or Polish names the same period in its
own words, and an answer that quoted it was refused although the source dated the site. `FOREIGN` maps
those words onto the table's own keys; the answer sends the English name, the quote stays in its
language. A word that means different periods in different regions stays out, as it does in the
table: `arcaico`, `formativo`, a bare `clásico`, the French `époque classique`.

A **late phase** is read in every language (`_BEFORE`, `_GLUED`, `_AFTER`: "Edad del Cobre Final",
"späte Kupferzeit", "Spätlatène", "tarda età del bronzo"). Where the table has a key of its own for it
("late bronze age") the wider word is refused with that key; where it has none ("late chalcolithic")
the name may be sent with "late" before it, and the band is the late phase's (`periods.late_band`),
whichever language the page is in.

A **span of phases** says its epoch once: "Middle to Late Bronze Age", "Bronce Medio y Final", "Früh- und
Spätbronzezeit". It is read with the epoch beside each phase (`_clauses`), so the first phase answers, the
wider word does too, and the late phase alone is not what the page names.

`band_year` is the year of a period-word answer under D136: the edge of the project's band in which
the epoch begins in the site's country, read by the rule the period correction of 2026-11-07 used
(`epoch_bands.option`: a coarse word takes the epoch of the site's own monument type, a "late" phase
its own band).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from functools import lru_cache
from typing import Any

from fields import classify as C
from fields import epoch_bands as EB
from pipeline import periods as P

#: Key of `pipeline.periods.PERIODS` -> the words other languages (and English variants) name it by,
#: with the case forms a sentence prints. A word that ends in `*` is read with any ending: the
#: adjectives ("neolithische", "неолитическое") and the cases ("Tunç Çağından", "gvozdenog doba"; "romana"
#: is written out, because "roman*" is Romania, and "romane" stands beside its noun: in French it is
#: Romanesque).
FOREIGN: Mapping[str, tuple[str, ...]] = {
    "prehistoric": (
        "prehistóric*", "prehistoria", "pré-históric*", "pré-história", "preistoric*", "preistoria",
        "préhistorique*", "préhistoire", "prähistorisch*", "vorgeschichtlich*", "urgeschichtlich*",
        "prehistorisch*", "prehistorie", "forhistorisk*",
        "förhistorisk*", "prehistoryczn*", "pradziejow*", "prehistorick*", "pravěk*", "prapovijesn*",
        "pretpovijesn*", "praistorijsk*", "prazgodovinsk*", "праисторијск*", "преисторијск*",
        "праисторическ*", "доисторическ*", "первобытн*", "доісторичн*", "первісн*", "προϊστορικ*",
        "tarih öncesi*", "prehistorik*", "őskori", "preistorie",
    ),
    "late prehistoric": (
        "late prehistory", "Prehistoria Reciente", "Prehistoria Tardía",
    ),
    "stone age": (
        "Edad de Piedra", "Idade da Pedra", "âge de la pierre", "età della pietra", "Steinzeit",
        "epoka kamienia", "epoki kamienia", "каменный век", "каменного века", "кам'яна доба",
        "Taş Devri*", "Taş Çağı*", "steentijd", "steinzeitlich*", "stenalder*", "steinalder*",
        "Edat de Pedra", "epoca pietrei",
        "каменног* доба", "камено доба", "kamen* doba", "kamen* dobu",
    ),
    "palaeolithic": (
        "Paläolithikum", "Altsteinzeit", "paleolit", "paleolitu", "paleolític*", "paléolithique*",
        "paläolithisch*", "altsteinzeitlich*", "Paläolithikums", "paleolityczn*", "палеолит*",
        "палеоліт*", "Paleolitik*", "Παλαιολιθικ*",
        "Yontma Taş Devri*", "Yontma Taş Çağı*", "starij* kamen* doba",
    ),
    "lower palaeolithic": (
        "Paleolítico Inferior", "Paléolithique inférieur", "Paleolitico inferiore",
        "Altpaläolithikum*", "altpaläolithisch*", "älteres Paläolithikum", "paleolit dolny",
        "paleolitu dolnego", "нижний палеолит", "нижнего палеолита", "нижнепалеолитическ*",
        "ранний палеолит", "раннего палеолита", "нижній палеоліт", "Alt Paleolitik*",
        "Κατώτερη Παλαιολιθική",
    ),
    "upper palaeolithic": (
        "Paleolítico Superior", "Paléolithique supérieur", "Paleolitico superiore",
        "Jungpaläolithikum", "paleolit górny", "верхний палеолит", "верхнего палеолита",
        "jungpaläolithisch*", "Jungpaläolithikums", "paleolitu górnego", "верхнепалеолитическ*",
        "верхній палеоліт", "Üst Paleolitik*", "Ανώτερη Παλαιολιθική",
    ),
    "middle palaeolithic": (
        "Paleolítico Medio", "Paléolithique moyen", "Mittelpaläolithikum", "средний палеолит",
        "среднего палеолита", "mittelpaläolithisch*", "Mittelpaläolithikums", "paleolit środkowy",
        "среднепалеолитическ*", "Orta Paleolitik*",
    ),
    "mesolithic": (
        "Mesolithikum", "Mittelsteinzeit", "mezolit", "mezolitu", "mesolític*", "mésolithique*",
        "mesolithisch*", "mittelsteinzeitlich*", "Mesolithikums", "mezolityczn*", "мезолит*",
        "мезоліт*", "Mezolitik*",
    ),
    "neolithic": (
        "Neolithikum", "Jungsteinzeit", "neolit", "neolitu", "yngre steinalder", "bondestenalder",
        "nieuwe steentijd", "neolític*", "néolithique*", "neolithisch*", "jungsteinzeitlich*",
        "Neolithikums", "neolityczn*", "неолит*", "неоліт*", "Neolitik*", "neolitsk*", "Νεολιθικ*",
        "jüngere Steinzeit", "jüngeren Steinzeit", "yngre stenålder*", "újkőkor*",
        "Cilalı Taş Devri*", "Cilalı Taş Çağı*", "mlađ* kamen* doba", "млађ* камен* доба",
        "neolitikum*",
    ),
    "early neolithic": (
        "Neolítico Antiguo", "Neolítico Inicial", "Néolithique ancien", "Neolitico antico",
        "Frühneolithikum", "ранний неолит", "раннего неолита", "Erken Neolitik", "İlk Neolitik",
        "frühneolithisch*", "Frühneolithikums", "ранненеолитическ*",
        "rani neolit*", "ranog neolita", "рани неолит*", "раног неолита",
    ),
    "middle neolithic": (
        "Neolítico Medio", "Néolithique moyen", "Mittelneolithikum", "mittelneolithisch*",
        "Mittelneolithikums",
    ),
    "late neolithic": (
        "Neolítico Final", "Neolítico Tardío", "Néolithique final", "Néolithique récent",
        "Neolitico finale", "Neolitico tardo", "Spätneolithikum", "Endneolithikum",
        "поздний неолит", "позднего неолита", "Geç Neolitik", "endneolithisch*", "Endneolithikums",
        "jungneolithisch*",
    ),
    "chalcolithic": (
        "Chalkolithikum", "Äneolithikum", "eneolit", "eneolitu", "Eneolithic", "Aeneolithic",
        "eneolitik", "calcolític*", "eneolític*", "chalcolithique*", "énéolithique*",
        "Kupfersteinzeit", "kupfersteinzeitlich*",
        "chalkolithisch*", "Chalkolithikums", "äneolithisch*", "eneolityczn*", "энеолит*",
        "енеоліт*", "енеолит*", "халколит*", "Kalkolitik*", "Χαλκολιθικ*",
    ),
    "copper age": (
        "Edad* del Cobre", "Idade do Cobre", "âge* du cuivre", "età del rame", "Kupferzeit",
        "медный век", "rézkor*", "bakren* doba", "bakarn* doba", "бакарн* доба", "doba měděná",
        "kupferzeitlich*", "Edat del Coure",
        "медного века", "epoka miedzi", "epoki miedzi", "Bakır Çağı*", "epoca cuprului",
    ),
    "bronze age": (
        "Edad* del Bronce", "Edad de Bronce", "Idade do Bronze", "âge* du bronze", "età del bronzo",
        "Edat del Bronze", "Bronzezeit", "epoka brązu", "epoki brązu", "doba bronzová",
        "době bronzové", "doby bronzové", "бронзов* век*", "эпох* бронзы",
        "бронзов* доб*", "доб* бронзи", "епох* бронзи",
        "бронзовата епоха", "Tunç Çağı*", "Bronz Çağı*", "Tunç Devri*", "bronzkor*",
        "brončan* doba", "brončan* dobu", "bronzan* doba", "bronzan* dobu", "brončanodobn*",
        "bronzanodobn*", "бронзан* доба", "бронзан* добу", "бронзанодобн*", "bronast* dob*",
        "bronstijd", "Εποχ* του Χαλκού", "bronzezeitlich*",
        "бронзовой эпохи", "bronzealder*", "bronsealder*", "bronsålder*", "bronzová",
        "epoca bronzului",
        "epoce brązu", "epocii bronzului", "epoca de bronz",
    ),
    "early bronze age": (
        "Bronce Antiguo", "Bronce Inicial", "Bronze ancien", "Bronzo antico", "Frühbronzezeit",
        "frühe Bronzezeit", "frühen Bronzezeit", "ранний бронзовый век", "раннего бронзового века",
        "ранней бронзы", "Erken Tunç Çağı*", "İlk Tunç Çağı*", "Πρώιμ* Εποχ* του Χαλκού",
        "frühbronzezeitlich*", "wczesna epoka brązu", "wczesnej epoki brązu",
        "Primera Edad del Bronce", "prima età del bronzo",
        "Eski Tunç Çağı*", "ran* brončan* doba", "ran* bronzan* doba", "ран* бронзан* доба",
    ),
    "middle bronze age": (
        "Bronce Medio", "Bronce Pleno", "Bronze moyen", "Bronzo medio", "Mittelbronzezeit",
        "mittlere Bronzezeit", "mittleren Bronzezeit", "среднего бронзового века", "средней бронзы",
        "Orta Tunç Çağı*", "Μέση* Εποχ* του Χαλκού", "mittelbronzezeitlich*", "среднебронзов*",
        "srednj* brončan* doba", "srednj* bronzan* doba", "средњ* бронзан* доба",
    ),
    "late bronze age": (
        "Bronce Final", "Bronce Tardío", "Bronze final", "Bronzo finale", "Bronzo recente",
        "Spätbronzezeit", "späte Bronzezeit", "späten Bronzezeit", "поздний бронзовый век",
        "позднего бронзового века", "поздней бронзы", "Geç Tunç Çağı*", "Son Tunç Çağı*",
        "Ύστερ* Εποχ* του Χαλκού", "jüngere Bronzezeit", "jüngeren Bronzezeit",
        "młodsza epoka brązu", "młodszej epoki brązu", "mladší doba bronzová",
        "mladší doby bronzové",
        "Urnenfelderzeit*", "urnenfelderzeitlich*", "Urnenfelderkultur",
        "finals de l'edat del bronze", "final de l'edat del bronze", "late Nordic Bronze Age",
        "jüngere nordische Bronzezeit", "jüngeren nordischen Bronzezeit",
    ),
    "iron age": (
        "Edad* del Hierro", "Edad de Hierro", "Idade do Ferro", "âge* du fer", "età del ferro",
        "Edat del Ferro", "Eisenzeit", "epoka żelaza", "epoki żelaza", "doba železná",
        "době železné", "doby železné", "железн* век*", "залізн* доб*",
        "залізн* вік*", "залізн* віц*", "железната епоха", "Demir Çağı*", "Demir Devri*", "vaskor*",
        "željezn* doba", "željezn* dobu", "gvozden* doba", "gvozden* dobu", "željeznodobn*",
        "gvozdenodobn*", "гвозден* доба", "гвозден* добу", "гвозденодобн*", "železn* dob*",
        "ijzertijd", "Εποχ* του Σιδήρου",
        "eisenzeitlich*", "jernalder*", "järnålder*", "железной эпохи", "epoca fierului",
        "epoce żelaza", "epocii fierului", "epoca de fier",
    ),
    "early iron age": (
        "Hierro Antiguo", "premier âge du fer", "prima età del ferro", "Früheisenzeit",
        "frühe Eisenzeit", "frühen Eisenzeit", "раннего железного века", "ранний железный век",
        "Erken Demir Çağı*", "wczesna epoka żelaza", "wczesnej epoki żelaza", "früheisenzeitlich*",
        "ältere Eisenzeit", "älteren Eisenzeit", "Primera Edad del Hierro", "Edad del Hierro I",
        "Primeira Idade do Ferro", "раннежелезн*", "ранн* залізн* вік*", "ранн* залізн* віку",
        "Πρώιμ* Εποχ* του Σιδήρου", "ran* željezn* doba", "ran* gvozden* doba", "ран* гвозден* доба",
    ),
    "late iron age": (
        "Segunda Edad del Hierro", "Edad del Hierro II", "Segunda Idade do Ferro",
        "second âge du fer", "deuxième âge du fer", "seconda età del ferro", "jüngere Eisenzeit",
        "jüngeren Eisenzeit", "młodsza epoka żelaza", "młodszej epoki żelaza",
    ),
    "hallstatt": (
        "Hallstatt", "Hallstattzeit", "Hallstattkultur", "Hallstattien", "kultura halsztacka",
        "hallstattzeitlich*", "halštatsk*", "halsztack*",
    ),
    "la tene": (
        "La Tène", "Latène", "Latènezeit", "Latènekultur", "kultura lateńska", "latènezeitlich*",
        "La-Tène-Zeit", "latènien*", "laténsk*",
        # "keltisch" alone reaches back into the Hallstatt time; "spätkeltisch" is the late La Tène time
        "spätkeltisch*",
    ),
    "mycenaean": (
        "micénic*", "miceneo", "micenea", "micenei", "micenee", "mycénien*", "mykenisch*", "mykeńsk*",
        "микенск*", "Μυκηναϊκ*", "Miken dönem*", "Miken uygarlı*", "Miken kültür*",
    ),
    "minoan": (
        "minoic*", "minoen*", "minoisch*", "minojsk*", "минойск*", "μινωικ*", "Minos dönem*",
        "Minos uygarlı*",
    ),
    "early minoan": (
        "Πρωτομινωικ*",
    ),
    "early helladic": (
        "Πρωτοελλαδικ*",
    ),
    "early cycladic": (
        "Πρωτοκυκλαδικ*",
    ),
    "middle minoan": (
        "Μεσομινωικ*",
    ),
    "middle helladic": (
        "Μεσοελλαδικ*",
    ),
    "middle cycladic": (
        "Μεσοκυκλαδικ*",
    ),
    "late minoan": (
        "Υστερομινωικ*",
    ),
    "late helladic": (
        "Υστεροελλαδικ*",
    ),
    "late cycladic": (
        "Υστεροκυκλαδικ*",
    ),
    "archaic greece": (
        "αρχαϊκ*", "Grecia arcaica", "Grèce archaïque", "archaic period", "archaic times",
        "archaic temple", "archaic temples", "archaische Zeit", "archaischer Zeit",
    ),
    "classical": (
        "κλασ* εποχ*", "κλασ* περιόδ*", "κλασ* περίοδ*", "κλασ* χρόν*", "κλασ* αρχαιότητ*",
        "Grecia clásica", "Grecia classica", "Grèce classique", "klassisches Griechenland",
    ),
    "geometric": (
        "γεωμετρικ* εποχ*", "γεωμετρικ* περιόδ*", "γεωμετρικ* περίοδ*", "γεωμετρικ* χρόν*",
    ),
    "hittite": (
        "hitit*", "ittit*", "hittite*", "hethitisch*", "Hethiter*", "hetyck*", "хеттск*", "χεττιτικ*",
    ),
    "nuragic": (
        "nuragic*", "nuragique*", "nuragisch*",
    ),
    "phoenician": (
        "fenici*", "phénicien*", "phönizisch*", "phönikisch*", "финикийск*", "fenicki*",
    ),
    "etruscan": (
        "etrusc*", "étrusque*", "etruskisch*", "этрусск*",
    ),
    "iberian": (
        "época ibérica", "periodo ibérico", "poblado ibérico", "poblat ibèric",
    ),
    "hellenistic period": (
        "época helenística", "periodo helenístico", "époque hellénistique", "période hellénistique",
        "età ellenistica", "periodo ellenistico", "Hellenismus", "okres hellenistyczny",
        "helenístic*", "hellénistique*", "ellenistic*", "hellenistisch*", "эллинистическ*",
        "елліністичн*", "елинистическ*", "hellenistyczn*", "Helenistik*", "ελληνιστικ*",
    ),
    "roman": (
        "época romana", "periodo romano", "époque romaine", "période romaine", "gallo-romain",
        "gallo-romaine", "età romana", "Römerzeit", "römerzeitlich", "okres rzymski",
        "Romeinse tijd", "romano", "romana", "romanos", "romanas", "romain", "romaine", "romains",
        "romaines", "romani", "teatre romà", "amfiteatre romà", "pont romà", "aqüeducte romà",
        "temple romà", "campament romà", "römisch*", "gallorömisch*", "provinzialrömisch*",
        "Romeins", "Romeinse", "romersk*", "римск*", "римськ*", "rzymsk*", "římsk*", "római",
        "Ρωμαϊκ*", "Roma dönem*", "Roma devri*", "Roma çağı*", "Roma tiyatrosu*", "Roma hamam*",
        "Roma tapınağı*", "Roma kenti*", "Roma şehri*", "Roma köprüsü*", "Roma villası*",
        "Roma yolu*", "Roma mezar*", "Roma nekropol*", "Roma kalesi*", "Roma yerleşim*",
        "Roma kolonisi*", "Roma su kemer*", "Roma sarnı*", "Roma stadyumu*", "Roma garnizon*",
        "Roma imparatorlu*",
        "ville romane", "terme romane", "rovine romane", "mura romane", "cisterne romane",
        "necropoli romane", "epoche romane", "vestigia romane", "rimskodobn*", "римскодобн*",
    ),
    "roman imperial": (
        "época imperial", "época altoimperial", "altoimperial*", "Alto Imperio", "Alto Impero",
        "epoca imperiale", "età imperiale", "Haut Empire", "époque impériale",
        "römische Kaiserzeit", "römischen Kaiserzeit", "kaiserzeitlich*",
    ),
    "roman republic": (
        "época republicana", "epoca repubblicana", "età repubblicana", "época tardorrepublicana",
        "époque républicaine", "römische Republik", "römischen Republik",
    ),
    "late roman": (
        "tardorroman*", "tardoroman*", "Bajo Imperio", "Baixo Império", "Basso Impero",
        "bajoimperial*", "Bas Empire", "późnorzymsk*", "late imperial Roman", "late Roman imperial",
        "späte Kaiserzeit", "späten Kaiserzeit", "spätkaiserzeitlich*", "tarda età imperiale",
        "tardo-imperiale", "tardoimperiale",
    ),
    "late antiquity": (
        "Antigüedad Tardía", "Antiguidade Tardia", "Antiquité tardive", "tarda antichità",
        "età tardoantica", "późny antyk", "поздняя античность", "поздней античности", "tardoantic*",
        "tardoantig*", "tardo antico", "tardo antica", "spätantik*", "późnoantyczn*",
        "позднеантичн*", "Geç Antik Çağ*", "Ύστερη Αρχαιότητα",
    ),
    "byzantine": (
        "época bizantina", "periodo bizantino", "époque byzantine", "età bizantina",
        "Bizans dönemi", "Bizans döneminde", "Bizans dönemine", "bizantin*", "byzantin*",
        "византийск*", "візантійськ*", "bizantyjsk*", "bizantyńsk*", "Bizans", "βυζαντιν*",
    ),
    "medieval": (
        "médiéval", "médiévale", "médiévales", "médiévaux", "medievali", "medievais",
        "mittelalterlich*", "średniowieczn*", "средневеков*", "середньовічн*", "middeleeuws*",
        "middelalderlig*", "medeltida", "středověk*", "srednjovjekovn*", "srednjovekovn*",
        "középkori", "Μεσαιωνικ*",
        "mediaeval",
    ),
    "middle ages": (
        "Edad Media", "Idade Média", "Edat Mitjana", "Moyen Âge", "Medioevo", "Medio Evo",
        "Mittelalter", "Mittelalters", "średniowiecze", "średniowiecza", "средневековья",
        "средневековье", "середньовіччя", "Orta Çağ*", "Ortaçağ*", "middeleeuwen", "middelalderen",
        "medeltiden", "középkor", "Μεσαίωνας",
    ),
    "early medieval": (
        "altomedieval*", "Alta Edad Media", "Alta Idade Média", "haut Moyen Âge", "alto medioevo",
        "altomedioevo", "Frühmittelalter*", "frühes Mittelalter", "frühen Mittelalter*",
        "раннесредневеков*", "раннего средневековья", "раннє середньовіччя", "ранньосередньовічн*",
        "wczesnośredniowieczn*", "wczesne średniowiecze", "wczesnego średniowiecza",
        "Erken Orta Çağ*", "Erken Ortaçağ*", "vroege middeleeuwen", "vroegmiddeleeuws*",
        "raně středověk*", "ranosrednjovjekovn*", "kora középkori",
        "early mediaeval",
    ),
    "high medieval": (
        "Plena Edad Media", "plenomedieval*", "Hochmittelalter*", "hohen Mittelalter*",
    ),
    "late middle ages": (
        "Baja Edad Media", "bajomedieval*", "Baixa Idade Média", "bas Moyen Âge",
        "Moyen Âge tardif", "basso medioevo", "bassomedieval*", "tardomedieval*",
        "Spätmittelalter*", "późne średniowiecze", "późnego średniowiecza", "позднее средневековье",
        "позднего средневековья",
        "late medieval", "late mediaeval",
    ),
    "tiwanaku": (
        "Tiahuanaco", "Tiwanaku", "Tihuanaco",
    ),
    "chanka": (
        "Chanca*", "Chanka*",
    ),
    "early horizon": (
        "Horizonte Temprano",
    ),
    "early intermediate period": (
        "Intermedio Temprano", "período Intermedio Temprano",
    ),
    "middle horizon": (
        "Horizonte Medio",
    ),
    "late intermediate period": (
        "Intermedio Tardío", "período Intermedio Tardío",
    ),
    "late horizon": (
        "Horizonte Tardío",
    ),
    "inca": (
        "época inca", "periodo inca", "incaic*", "incásic*", "Tahuantinsuyo",
        "Tawantinsuyu",
    ),
    "wari": (
        "cultura Wari", "cultura Huari", "época Wari", "época Huari",
    ),
    "moche": (
        "cultura Moche", "cultura Mochica", "mochica",
    ),
    "chimu": (
        "cultura Chimú", "Chimú",
    ),
    "chavin": (
        "cultura Chavín", "Chavín",
    ),
    "preclassic": (
        "Preclásico", "Préclassique", "Präklassik", "periodo Preclásico",
    ),
    "early preclassic": (
        "Preclásico Temprano",
    ),
    "middle preclassic": (
        "Preclásico Medio",
    ),
    "late preclassic": (
        "Preclásico Tardío",
    ),
    "early classic": (
        "Clásico Temprano", "Classique ancien", "frühe Klassik",
    ),
    "late classic": (
        "Clásico Tardío", "Classique récent", "späte Klassik",
    ),
    "terminal classic": (
        "Clásico Terminal",
    ),
    "postclassic": (
        "Posclásico", "Postclásico", "Postclassique", "Postklassik",
    ),
    "early postclassic": (
        "Posclásico Temprano", "Postclásico Temprano",
    ),
    "late postclassic": (
        "Posclásico Tardío", "Postclásico Tardío",
    ),
}  # fmt: skip

#: The words that make a phase the late one, on the folded text: before the epoch ("späte
#: Bronzezeit", "Geç Tunç Çağı", "поздней бронзы"), grown together with it ("Spätbronzezeit",
#: "позднебронзовый") and after it ("Bronce Final", "Bronze récent"). `jünger`, `yngre` and `segunda`
#: are none: they stand in the forms of the epoch they belong to ("jüngere Steinzeit" is the
#: Neolithic); only "yngre bronsålder" is the late half of its epoch. `son` is Turkish only before a Turkish name ("son âge du fer" is French for "its").
_BEFORE = (
    r"late|laat|spate[mnrs]?|ausgehende[mnrs]?|tard[oa]|sen|gec|"
    r"son(?= (?:tunc|bronz|demir|neolitik|kalkolitik|helenistik))|yngre(?= bron[sz]e?alder)|"
    r"(?:поздн|пізн|късн|касн|pozn|pozdn|kasn|keso|υστερ)\w*"
)
_GLUED = "spat|tardo|поздне|пізньо|късно|pozno|pozdne|kasno|keso"
_AFTER = r"final(?:e|es|s)?|tardi[oa]s?|tardiv[eo]|tardifs?|tarda|recente?s?|reciente|tarziu|tarzie"
#: Two spellings of one period, each a key of the table.
_SPELLINGS = (("prehistoric", "prehistory"), *(
    (f"{phase}palaeolithic", f"{phase}paleolithic") for phase in ("", "lower ", "middle ", "upper ")
))  # fmt: skip
#: The epochs whose late phase the table holds under a name that is not "late <epoch>".
_LATE_KEYS = {"medieval": "late middle ages", "prehistory": "late prehistoric"}


def folded(text: str) -> str:
    """`text` as the period table folds a name, with the letters that do not decompose written plain."""
    return P.fold_name(C.plain_letters(text))


def _form(form: str) -> str:
    """The pattern of one form on the folded text: a word that ends in `*` with any ending."""
    return " ".join(
        re.escape(folded(word.rstrip("*"))) + (r"\w*" if word.endswith("*") else "")
        for word in form.split()
    )


def _forms(forms: Sequence[str]) -> str:
    return "|".join(sorted(map(_form, forms), key=len, reverse=True))


#: The mentions of each period in a folded clause, with the word that makes one the late phase. What
#: came before or after a period ("pre-romain") is not it.
_FOREIGN = {
    key: re.compile(
        rf"(?<!\w)(?<!pre )(?<!post )(?:(?P<before>{_BEFORE}) |(?P<glued>{_GLUED}))?"
        rf"(?:{_forms(forms)})(?: (?P<after>{_AFTER}))?(?!\w)"
    )
    for key, forms in FOREIGN.items()
}
_ENGLISH = {
    key: re.compile(rf"(?<!\w)(?P<before>late )?(?:{_forms(forms)})(?!\w)")
    for key, forms in P._FORMS.items()
}

# ---- a span of phases that says its epoch once
#: A phase before its epoch ("Middle to Late Bronze Age", "ältere und jüngere Eisenzeit", "Orta ve Geç
#: Tunç Çağı", "premier et second âge du fer", "Alta y Baja Edad Media"), on the folded text.
_PHASE_BEFORE = (
    r"early|earlier|mid|middle|high|late|later|terminal|lower|upper|first|second|old|new|"
    r"fruhe[mnrs]?|mittlere[mnrs]?|spate[mnrs]?|altere[mnrs]?|jungere[mnrs]?|hohe[mnrs]?|"
    r"premiere?|seconde?|deuxieme|haut|bas|primera|segunda|primeira|prima|seconda|"
    r"alt[ao]|baj[ao]|baixa|basso|plena|erken|ilk|orta|gec|son|"
    r"(?:ранн|раннь|средн|середн|поздн|пізн|средњ|касн|srednj|kasn|wczesn|pozn|pozdn|starsz|mlodsz)\w*|"
    r"ран(?:о|ог|и)|ran(?:o|og|oga|i)|starsi|stredni|mladsi|korai?|kozepso|keso|"
    r"πρωιμ\w*|μεσης?|υστερ\w*"
)
#: The same grown together with it: "Früh- und Spätbronzezeit".
_PHASE_GLUED = "fruh|mittel|spat|jung|alt|end|hoch"
#: A phase after its epoch: "Bronce Medio y Final", "Bronze moyen et final", "Clásico Temprano y Tardío".
_PHASE_AFTER = (
    r"antigu[ao]|antig[ao]|antic[ao]|ancien(?:ne)?|inicial|tempran[ao]|medi[ao]|moyen(?:ne)?|plen[ao]|"
    r"final(?:e|es|s)?|tardi[ao]|tardif|tard[ao]|recente?s?|reciente|superiore?|superieur|inferiore?|"
    r"inferieur|terminal"
)
#: What stands between two phases of one epoch. A dash and a slash are kept as "/" (`_marked`).
_JOIN = (
    r" (?:(?:[,/]|to|and|or|until|till|through|into|the|possibly|perhaps|probably|"
    r"y|e|o|u|a|al|alla|hasta|ao|ou|et|au|ed|und|bis|oder|ve|veya|ile|и|или|до|та|або|і|i|lub|do|ili|az|"
    r"nebo|es|και|εως|η|"
    r"in die|zum|zur|die|der|den|das|le|la|les|el|il) )+"
)


def _heads(phase: str) -> str:
    """The pattern of what a phase stands beside: every form, and what is left of it without `phase`
    ("Bronce" of "Bronce Medio", "бронзы" of "ранней бронзы", "horizon" of "early horizon")."""
    found = set()
    for forms in (*FOREIGN.values(), *P._FORMS.values()):
        for form in forms:
            plain = " ".join(folded(w) + "*" * w.endswith("*") for w in form.split())
            found |= {plain, re.sub(phase, "", plain)}
    # "ages" alone would split "late middle ages"
    return _forms(sorted(found - {"ages"}))


_HEADS_BEFORE = _heads(rf"^(?:{_PHASE_BEFORE}) ")
_HEADS_AFTER = _heads(rf" (?:{_PHASE_AFTER})$")
_AGES = "stone|copper|bronze|iron"
_ZEIT = "stein|kupfer|bronze|eisen|latene|hallstatt"
#: "the Early and Middle Bronze Ages" names two phases of one age.
_AGES_PLURAL = re.compile(rf"(?<!\w)({_AGES}) ages(?!\w)")
#: "Late Bronze and Early Iron Age", "Bronze- und Eisenzeit": the first age says neither "age" nor "zeit".
_AGE_ONCE = re.compile(
    rf"(?<!\w)({_AGES})(?=(?:{_JOIN}(?:(?:{_PHASE_BEFORE}) )?(?:{_AGES}))+ age(?!\w))"
)
_ZEIT_ONCE = re.compile(
    rf"(?<!\w)((?:{_PHASE_GLUED})?(?:{_ZEIT}))(?=(?: /{_JOIN}(?:{_PHASE_GLUED})?(?:{_ZEIT}))+zeit)"
)
_SPAN_BEFORE = re.compile(
    rf"(?<!\w)(?P<first>(?:(?:{_PHASE_BEFORE}){_JOIN})+)(?P<last>{_PHASE_BEFORE}) "
    rf"(?P<epoch>{_HEADS_BEFORE})(?!\w)"
)
_SPAN_GLUED = re.compile(
    rf"(?<!\w)(?P<first>(?:(?:{_PHASE_GLUED}){_JOIN})+)(?P<last>{_PHASE_GLUED})"
    rf"(?P<epoch>{_HEADS_BEFORE})(?!\w)"
)
_SPAN_AFTER = re.compile(
    rf"(?<!\w)(?P<epoch>{_HEADS_AFTER}) (?P<first>{_PHASE_AFTER})"
    rf"(?P<rest>(?:{_JOIN}(?:{_PHASE_AFTER}))+)(?!\w)"
)


def _marked(quote: str) -> str:
    """`quote` folded, with the ends of its clauses, its commas and its dashes still in it."""
    parts = re.split(r"([-‐‑–—/,]|[.;:!?()\[\]]+)", quote.replace("&", " and "))
    marks = ["," if p == "," else "/" if p in "-‐‑–—/" else "." for p in parts[1::2]]
    words = [_AGES_PLURAL.sub(r"\1 age", folded(p)) for p in parts[::2]]
    return " ".join(x for pair in zip(words, [*marks, ""], strict=True) for x in pair if x)


@lru_cache(maxsize=4096)
def _clauses(quote: str) -> tuple[str, ...]:
    """The clauses of `quote` ("the Iron Age. Recent excavations" names no late phase), folded, with
    the epoch of a span beside each of its phases: "middle to late bronze age" reads "middle bronze age
    to late bronze age"."""

    def before(m: re.Match[str], phases: str = _PHASE_BEFORE, space: str = " ") -> str:
        first = re.sub(rf"(?<!\w)(?:{phases})(?!\w)", rf"\g<0>{space}{m['epoch']}", m["first"])
        return f"{first}{m['last']}{space}{m['epoch']}"

    def glued(m: re.Match[str]) -> str:
        return before(m, _PHASE_GLUED, "")

    def after(m: re.Match[str]) -> str:
        rest = re.sub(rf"(?<!\w)(?:{_PHASE_AFTER})(?!\w)", rf"{m['epoch']} \g<0>", m["rest"])
        return f"{m['epoch']} {m['first']}{rest}"

    text = _ZEIT_ONCE.sub(r"\1zeit", _AGE_ONCE.sub(r"\1 age", _marked(quote)))
    text = _SPAN_AFTER.sub(after, _SPAN_GLUED.sub(glued, _SPAN_BEFORE.sub(before, text)))
    return tuple(" ".join(c.replace("/", " ").split()) for c in re.split("[.,]", text))


def _late_key(key: str) -> str | None:
    """The table's own key of the late phase of `key`, or None when it holds none."""
    late = _LATE_KEYS.get(key, f"late {key}")
    return late if late in P.PERIODS else None


def _matches(key: str | None, clause: str) -> list[re.Match[str]]:
    return list(_FOREIGN[key].finditer(clause)) if key in _FOREIGN else []


def _foreign(quote: str, key: str) -> list[re.Match[str]]:
    return [m for clause in _clauses(quote) for m in _matches(key, clause)]


def _spellings(key: str) -> tuple[str, ...]:
    return next((pair for pair in _SPELLINGS if key in pair), (key,))


def _is_late(mention: re.Match[str]) -> bool:
    return any(mention.groupdict().values())


def _mentions(quote: str, key: str) -> list[bool]:
    """Each mention of the epoch `key` in `quote`, in any language: whether it is the late phase, by
    the word beside it - in either reading of the same words: "La Tène" is English and French - or
    because a form of the late key holds it ("jüngeren Eisenzeit")."""
    said = []
    keys = _spellings(key)
    for clause in _clauses(quote):
        found = [m for k in keys for m in (*_ENGLISH[k].finditer(clause), *_matches(k, clause))]
        late = [m.span() for m in (*_matches(_late_key(key), clause), *filter(_is_late, found))]
        said += [any(a <= m.start() and m.end() <= b for a, b in late) for m in found]
    return said


def _only_late(quote: str, key: str) -> bool:
    """Whether `quote` names the epoch `key` and each time its late phase."""
    mentions = _mentions(quote, key)
    return bool(mentions) and all(mentions)


def _late_without_key(quote: str, key: str) -> bool:
    return _late_key(key) is None and _only_late(quote, key)


def _read(name: str) -> tuple[str, bool]:
    """The table's key a period name is read under and whether it names the late phase of it: "late
    chalcolithic" is no key, its epoch is; "late medieval" is the key "late middle ages".
    `PeriodError` for a name neither way reads."""
    key = P._key_of(name)
    if key is not None:
        return key, False
    words = P.fold_name(name)
    epoch = P._key_of(words.removeprefix("late ")) if words.startswith("late ") else None
    if epoch is None:
        P.period_of(name)  # raises: the vocabulary does not know it
    own = _late_key(str(epoch))
    return (own, False) if own is not None else (str(epoch), True)


def _names_key(quote: str, key: str) -> bool:
    return (
        P.states_period(quote, key)
        or any(P.states_period(clause, key) for clause in _clauses(quote))
        or bool(_foreign(quote, key))
        or any(
            _is_late(m)
            for epoch in _FOREIGN
            if _late_key(epoch) == key
            for m in _foreign(quote, epoch)
        )
    )


def names_period(quote: str, name: str) -> bool:
    """Whether `quote` names the period `name`, in English or in one of the words of `FOREIGN`: a
    name of the table, or "late" and one."""
    key, late = _read(name)
    if late:
        return any(_mentions(quote, key))
    return any(_names_key(quote, spelling) for spelling in _spellings(key))


def named_in(quote: str) -> str | None:
    """The period of the longest foreign word `quote` holds, for the refusal of an answer that names
    another one or a year."""
    found = [(len(m[0]), key, _is_late(m)) for key in _FOREIGN for m in _foreign(quote, key)]
    if not found:
        return None
    _length, key, late = max(found)
    return (_late_key(key) or f"late {key}") if late and not key.startswith("late ") else key


def band_year(name: str, site: Mapping[str, Any], quotes: Sequence[str]) -> int:
    """The year a period-word answer writes under D136: the edge of the band in which `name` begins
    at `site` (its `site_type`, `name` and `country`, `answers.read_beside`). The quote that names
    the period says whether it is the epoch's "late" phase, and with the site's type and name which
    monument a coarse word stands beside (D137). `PeriodError` for a name the table does not hold,
    and for the wider word where the quote names a late phase the table has a key for."""
    key, late = _read(name)
    if late:
        return P.late_band(key, country=site["country"]).edge
    naming = [quote for quote in quotes if names_period(quote, name)]
    phase = next((quote for quote in naming if _only_late(quote, key)), None)
    own = _late_key(key)
    if phase is not None and own is not None:
        raise P.PeriodError(
            f"the quote names the late phase of {name!r}: answer with {own!r}, which the "
            "vocabulary holds"
        )
    sentence = phase or next(iter(naming), "")
    return int(EB.option(key, dict(site), sentence, late=_late_without_key)["edge"])
