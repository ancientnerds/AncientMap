"""Period names of other languages, and the band a period word writes (lane wd5, D136 and D137).

`pipeline.periods` holds English names. A register in Spanish or Polish names the same period in its
own words, and an answer that quoted it was refused although the source dated the site. `FOREIGN` maps
those words onto the table's own keys; the answer sends the English name, the quote stays in its
language. A word that means different periods in different regions stays out, as it does in the
table: `arcaico`, `formativo`, a bare `clásico`.

A **late phase** is read in every language (`_BEFORE`, `_GLUED`, `_AFTER`: "Edad del Cobre Final",
"späte Kupferzeit", "Spätlatène", "tarda età del bronzo"). Where the table has a key of its own for it
("late bronze age") the wider word is refused with that key; where it has none ("late chalcolithic")
the name may be sent with "late" before it, and the band is the epoch's end (`periods.late_band`),
whichever language the page is in.

`band_year` is the year of a period-word answer under D136: the edge of the project's band in which
the epoch begins in the site's country, read by the rule the period correction of 2026-11-07 used
(`epoch_bands.option`: a coarse word takes the epoch of the site's own monument type, a "late" phase
the epoch's end).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from fields import classify as C
from fields import epoch_bands as EB
from pipeline import periods as P

#: Key of `pipeline.periods.PERIODS` -> the words other languages (and English variants) name it by,
#: with the case forms a sentence prints. A form that ends in `*` is read with any ending: the
#: adjectives ("neolithische", "неолитическое", "romana" is written out, because "roman*" is Romania).
FOREIGN: Mapping[str, tuple[str, ...]] = {
    "stone age": (
        "Edad de Piedra", "Idade da Pedra", "âge de la pierre", "età della pietra", "Steinzeit",
        "epoka kamienia", "epoki kamienia", "каменный век", "каменного века", "кам'яна доба",
        "Taş Devri", "Taş Çağı", "steentijd", "steinzeitlich*", "stenalder*", "steinalder*",
        "Edat de Pedra", "epoca pietrei",
    ),
    "palaeolithic": (
        "Paläolithikum", "Altsteinzeit", "paleolit", "paleolitu", "paleolític*", "paléolithique*",
        "paläolithisch*", "altsteinzeitlich*", "Paläolithikums", "paleolityczn*", "палеолит*",
        "палеоліт*", "Paleolitik*", "Παλαιολιθικ*",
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
    ),
    "early neolithic": (
        "Neolítico Antiguo", "Neolítico Inicial", "Néolithique ancien", "Neolitico antico",
        "Frühneolithikum", "ранний неолит", "раннего неолита", "Erken Neolitik", "İlk Neolitik",
        "frühneolithisch*", "Frühneolithikums", "ранненеолитическ*",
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
        "chalkolithisch*", "Chalkolithikums", "äneolithisch*", "eneolityczn*", "энеолит*",
        "енеоліт*", "енеолит*", "халколит*", "Kalkolitik*", "Χαλκολιθικ*",
    ),
    "copper age": (
        "Edad del Cobre", "Idade do Cobre", "âge du cuivre", "età del rame", "Kupferzeit",
        "медный век", "rézkor", "bakreno doba", "doba měděná", "kupferzeitlich*", "Edat del Coure",
        "медного века", "epoka miedzi", "epoki miedzi", "Bakır Çağı", "rézkori", "epoca cuprului",
    ),
    "bronze age": (
        "Edad del Bronce", "Edad de Bronce", "Idade do Bronze", "âge du bronze", "età del bronzo",
        "Edat del Bronze", "Bronzezeit", "epoka brązu", "epoki brązu", "doba bronzová",
        "době bronzové", "doby bronzové", "бронзовый век", "бронзового века", "эпоха бронзы",
        "эпохи бронзы", "бронзова доба", "бронзової доби", "доби бронзи", "епоха бронзи",
        "бронзовата епоха", "Tunç Çağı", "Bronz Çağı", "Tunç Devri", "bronzkor", "bronzkori",
        "brončano doba", "bronstijd", "Εποχή του Χαλκού", "Εποχής του Χαλκού", "bronzezeitlich*",
        "бронзовой эпохи", "доба бронзи", "bronzealder*", "bronsealder*", "bronsålder*", "bronzová",
        "epoca bronzului",
    ),
    "early bronze age": (
        "Bronce Antiguo", "Bronce Inicial", "Bronze ancien", "Bronzo antico", "Frühbronzezeit",
        "frühe Bronzezeit", "frühen Bronzezeit", "ранний бронзовый век", "раннего бронзового века",
        "ранней бронзы", "Erken Tunç Çağı", "İlk Tunç Çağı", "Πρώιμη Εποχή του Χαλκού",
        "frühbronzezeitlich*", "wczesna epoka brązu", "wczesnej epoki brązu",
        "Primera Edad del Bronce", "prima età del bronzo",
    ),
    "middle bronze age": (
        "Bronce Medio", "Bronce Pleno", "Bronze moyen", "Bronzo medio", "Mittelbronzezeit",
        "mittlere Bronzezeit", "mittleren Bronzezeit", "среднего бронзового века", "средней бронзы",
        "Orta Tunç Çağı", "Μέση Εποχή του Χαλκού", "mittelbronzezeitlich*", "среднебронзов*",
    ),
    "late bronze age": (
        "Bronce Final", "Bronce Tardío", "Bronze final", "Bronzo finale", "Bronzo recente",
        "Spätbronzezeit", "späte Bronzezeit", "späten Bronzezeit", "поздний бронзовый век",
        "позднего бронзового века", "поздней бронзы", "Geç Tunç Çağı", "Son Tunç Çağı",
        "Ύστερη Εποχή του Χαλκού", "jüngere Bronzezeit", "jüngeren Bronzezeit",
        "młodsza epoka brązu", "młodszej epoki brązu", "mladší doba bronzová",
        "mladší doby bronzové",
    ),
    "iron age": (
        "Edad del Hierro", "Edad de Hierro", "Idade do Ferro", "âge du fer", "età del ferro",
        "Edat del Ferro", "Eisenzeit", "epoka żelaza", "epoki żelaza", "doba železná",
        "době železné", "doby železné", "железный век", "железного века", "залізна доба",
        "залізної доби", "залізний вік", "железната епоха", "Demir Çağı", "Demir Devri", "vaskor",
        "vaskori", "željezno doba", "ijzertijd", "Εποχή του Σιδήρου", "Εποχής του Σιδήρου",
        "eisenzeitlich*", "jernalder*", "järnålder*", "железной эпохи", "epoca fierului",
    ),
    "early iron age": (
        "Hierro Antiguo", "premier âge du fer", "prima età del ferro", "Früheisenzeit",
        "frühe Eisenzeit", "frühen Eisenzeit", "раннего железного века", "ранний железный век",
        "Erken Demir Çağı", "wczesna epoka żelaza", "wczesnej epoki żelaza", "früheisenzeitlich*",
        "ältere Eisenzeit", "älteren Eisenzeit", "Primera Edad del Hierro", "Edad del Hierro I",
        "Primeira Idade do Ferro", "раннежелезн*", "ранній залізний вік",
    ),
    "late iron age": (
        "Segunda Edad del Hierro", "Edad del Hierro II", "Segunda Idade do Ferro",
        "second âge du fer", "deuxième âge du fer", "seconda età del ferro", "jüngere Eisenzeit",
        "jüngeren Eisenzeit", "młodsza epoka żelaza", "młodszej epoki żelaza",
    ),
    "hallstatt": (
        "Hallstattzeit", "Hallstattkultur", "Hallstattien", "kultura halsztacka",
        "hallstattzeitlich*", "halštatsk*", "halsztack*",
    ),
    "la tene": (
        "La Tène", "Latène", "Latènezeit", "Latènekultur", "kultura lateńska", "latènezeitlich*",
        "La-Tène-Zeit", "latènien*", "laténsk*",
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
        "bajoimperial*", "Bas Empire", "późnorzymsk*",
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
    ),
    "high medieval": (
        "Plena Edad Media", "plenomedieval*", "Hochmittelalter*", "hohen Mittelalter*",
    ),
    "late middle ages": (
        "Baja Edad Media", "bajomedieval*", "Baixa Idade Média", "bas Moyen Âge",
        "Moyen Âge tardif", "basso medioevo", "bassomedieval*", "tardomedieval*",
        "Spätmittelalter*", "późne średniowiecze", "późnego średniowiecza", "позднее средневековье",
        "позднего средневековья",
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
        "época inca", "periodo inca", "incaico", "incaica", "época incaica",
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
#: Neolithic). `son` is Turkish only before a Turkish name ("son âge du fer" is French for "its").
_BEFORE = (
    r"late|laat|spate[mnrs]?|ausgehende[mnrs]?|tard[oa]|sen|gec|"
    r"son(?= (?:tunc|bronz|demir|neolitik|kalkolitik|helenistik))|"
    r"(?:поздн|пізн|късн|pozn|pozdn|kasn|keso|υστερ)\w*"
)
_GLUED = "spat|tardo|поздне|пізньо|късно|pozno|pozdne|kasno|keso"
_AFTER = r"final(?:e|es|s)?|tardi[oa]s?|tardiv[eo]|tardifs?|tarda|recente?s?|reciente|tarziu|tarzie"
#: Two spellings of one period, each a key of the table.
_SPELLINGS = tuple((f"{phase}palaeolithic", f"{phase}paleolithic") for phase in
                   ("", "lower ", "middle ", "upper "))  # fmt: skip


def folded(text: str) -> str:
    """`text` as the period table folds a name, with the letters that do not decompose written plain."""
    return P.fold_name(C.plain_letters(text))


def _forms(forms: Sequence[str]) -> str:
    words = [re.escape(folded(f.rstrip("*"))) + (r"\w*" if f.endswith("*") else "") for f in forms]
    return "|".join(sorted(words, key=len, reverse=True))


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
#: A clause ends here: "the Iron Age. Recent excavations" names no late phase.
_CLAUSE = re.compile(r"[.,;:!?()\[\]]+")


def _matches(key: str, clause: str) -> list[re.Match[str]]:
    return list(_FOREIGN[key].finditer(clause)) if key in _FOREIGN else []


def _foreign(quote: str, key: str) -> list[re.Match[str]]:
    return [m for clause in _CLAUSE.split(quote) for m in _matches(key, folded(clause))]


def _is_late(mention: re.Match[str]) -> bool:
    return any(mention.groupdict().values())


def _mentions(quote: str, key: str) -> list[bool]:
    """Each mention of the epoch `key` in `quote`, in any language: whether it is the late phase, by
    the word beside it or because a form of the late key holds it ("jüngeren Eisenzeit")."""
    said = []
    for clause in map(folded, _CLAUSE.split(quote)):
        own = [m.span() for m in _matches(f"late {key}", clause)]
        for m in (*_ENGLISH[key].finditer(clause), *_matches(key, clause)):
            said.append(_is_late(m) or any(a <= m.start() and m.end() <= b for a, b in own))
    return said


def _only_late(quote: str, key: str) -> bool:
    """Whether `quote` names the epoch `key` and each time its late phase."""
    mentions = _mentions(quote, key)
    return bool(mentions) and all(mentions)


def _late_without_key(quote: str, key: str) -> bool:
    return f"late {key}" not in P.PERIODS and _only_late(quote, key)


def _read(name: str) -> tuple[str, bool]:
    """The table's key a period name is read under and whether it names the late phase of it: "late
    chalcolithic" is no key, its epoch is. `PeriodError` for a name neither way reads."""
    key = P._key_of(name)
    if key is not None:
        return key, False
    words = P.fold_name(name)
    epoch = P._key_of(words.removeprefix("late ")) if words.startswith("late ") else None
    if epoch is None:
        P.period_of(name)  # raises: the vocabulary does not know it
    return str(epoch), True


def _names_key(quote: str, key: str) -> bool:
    epoch = key.removeprefix("late ")
    return (
        P.states_period(quote, key)
        or bool(_foreign(quote, key))
        or (epoch != key and any(map(_is_late, _foreign(quote, epoch))))
    )


def names_period(quote: str, name: str) -> bool:
    """Whether `quote` names the period `name`, in English or in one of the words of `FOREIGN`: a
    name of the table, or "late" and one."""
    key, late = _read(name)
    if late:
        return any(_mentions(quote, key))
    spelled = next((pair for pair in _SPELLINGS if key in pair), (key,))
    return any(_names_key(quote, spelling) for spelling in spelled)


def named_in(quote: str) -> str | None:
    """The period of the longest foreign word `quote` holds, for the refusal of an answer that names
    another one or a year."""
    found = [(len(m[0]), key, _is_late(m)) for key in _FOREIGN for m in _foreign(quote, key)]
    if not found:
        return None
    _length, key, late = max(found)
    return f"late {key}" if late and not key.startswith("late ") else key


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
    if phase is not None and f"late {key}" in P.PERIODS:
        raise P.PeriodError(
            f"the quote names the late phase of {name!r}: answer with 'late {key}', which the "
            "vocabulary holds"
        )
    sentence = phase or next(iter(naming), "")
    return int(EB.option(key, dict(site), sentence, late=_late_without_key)["edge"])
