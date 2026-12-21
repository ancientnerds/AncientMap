"""Period names of other languages, and the band a period word writes (lane wd5, D136 and D137).

`pipeline.periods` holds English names. A register in Spanish or Polish names the same period in its
own words, and an answer that quoted it was refused although the source dated the site. `FOREIGN` maps
those words onto the table's own keys; the answer sends the English name, the quote stays in its
language. A word that means different periods in different regions stays out, as it does in the
table: `arcaico`, `formativo`, a bare `clásico`.

`band_year` is the year of a period-word answer under D136: the edge of the project's band in which
the epoch begins in the site's country, read by the rule the period correction of 2026-11-07 used
(`epoch_bands.option`: a coarse word takes the epoch of the site's own monument type, a "late" phase
the epoch's end).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fields import classify as C
from fields import epoch_bands as EB
from pipeline import periods as P

#: Key of `pipeline.periods.PERIODS` -> the words other languages (and English variants) name it by,
#: with the case forms a sentence prints.
FOREIGN: Mapping[str, tuple[str, ...]] = {
    "stone age": (
        "Edad de Piedra", "Idade da Pedra", "âge de la pierre", "età della pietra", "Steinzeit",
        "epoka kamienia", "epoki kamienia", "каменный век", "каменного века", "кам'яна доба",
        "Taş Devri", "Taş Çağı", "steentijd", "stenalderen", "stenåldern", "steinalderen",
    ),
    "palaeolithic": (
        "Paleolítico", "Paléolithique", "Paleolitico", "Paläolithikum", "Altsteinzeit", "paleolit",
        "paleolitu", "палеолит", "палеолита", "палеоліт", "Paleolitik", "paleolitikum",
        "Παλαιολιθική",
    ),
    "upper palaeolithic": (
        "Paleolítico Superior", "Paléolithique supérieur", "Paleolitico superiore",
        "Jungpaläolithikum", "paleolit górny", "верхний палеолит", "верхнего палеолита",
        "Üst Paleolitik",
    ),
    "middle palaeolithic": (
        "Paleolítico Medio", "Paléolithique moyen", "Paleolitico medio", "Mittelpaläolithikum",
        "средний палеолит", "среднего палеолита", "Orta Paleolitik",
    ),
    "mesolithic": (
        "Mesolítico", "Mésolithique", "Mesolitico", "Mesolithikum", "Mittelsteinzeit", "mezolit",
        "mezolitu", "мезолит", "мезолита", "мезоліт", "Mezolitik",
    ),
    "neolithic": (
        "Neolítico", "Néolithique", "Neolitico", "Neolithikum", "Jungsteinzeit", "neolit", "neolitu",
        "неолит", "неолита", "неоліт", "неоліту", "Neolitik", "neolitikum", "Νεολιθική",
        "Νεολιθικής", "yngre stenalder", "yngre steinalder", "bondestenalder", "nieuwe steentijd",
    ),
    "early neolithic": (
        "Neolítico Antiguo", "Neolítico Inicial", "Néolithique ancien", "Neolitico antico",
        "Frühneolithikum", "ранний неолит", "раннего неолита", "Erken Neolitik", "İlk Neolitik",
    ),
    "middle neolithic": (
        "Neolítico Medio", "Néolithique moyen", "Neolitico medio", "Mittelneolithikum",
    ),
    "late neolithic": (
        "Neolítico Final", "Neolítico Tardío", "Néolithique final", "Néolithique récent",
        "Neolitico finale", "Neolitico tardo", "Spätneolithikum", "Endneolithikum",
        "поздний неолит", "позднего неолита", "Geç Neolitik",
    ),
    "chalcolithic": (
        "Calcolítico", "Chalcolithique", "Calcolitico", "Eneolitico", "Eneolítico", "Énéolithique",
        "Chalkolithikum", "Äneolithikum", "eneolit", "eneolitu", "Eneolithic", "Aeneolithic",
        "энеолит", "энеолита", "енеоліт", "енеоліту", "енеолит", "Kalkolitik", "eneolitik",
        "Χαλκολιθική",
    ),
    "copper age": (
        "Edad del Cobre", "Idade do Cobre", "âge du cuivre", "età del rame", "Kupferzeit",
        "медный век", "rézkor", "bakreno doba", "doba měděná",
    ),
    "bronze age": (
        "Edad del Bronce", "Edad de Bronce", "Idade do Bronze", "âge du bronze", "età del bronzo",
        "Edat del Bronze", "Bronzezeit", "epoka brązu", "epoki brązu", "doba bronzová",
        "době bronzové", "doby bronzové", "бронзовый век", "бронзового века", "эпоха бронзы",
        "эпохи бронзы", "бронзова доба", "бронзової доби", "доби бронзи", "епоха бронзи",
        "бронзовата епоха", "Tunç Çağı", "Bronz Çağı", "Tunç Devri", "bronzkor", "bronzkori",
        "brončano doba", "bronstijd", "bronzealderen", "bronsealderen", "bronsåldern",
        "Εποχή του Χαλκού", "Εποχής του Χαλκού",
    ),
    "early bronze age": (
        "Bronce Antiguo", "Bronce Inicial", "Bronze ancien", "Bronzo antico", "Frühbronzezeit",
        "frühe Bronzezeit", "frühen Bronzezeit", "ранний бронзовый век", "раннего бронзового века",
        "ранней бронзы", "Erken Tunç Çağı", "İlk Tunç Çağı", "Πρώιμη Εποχή του Χαλκού",
    ),
    "middle bronze age": (
        "Bronce Medio", "Bronce Pleno", "Bronze moyen", "Bronzo medio", "Mittelbronzezeit",
        "mittlere Bronzezeit", "mittleren Bronzezeit", "среднего бронзового века",
        "средней бронзы", "Orta Tunç Çağı", "Μέση Εποχή του Χαλκού",
    ),
    "late bronze age": (
        "Bronce Final", "Bronce Tardío", "Bronze final", "Bronzo finale", "Bronzo recente",
        "Spätbronzezeit", "späte Bronzezeit", "späten Bronzezeit", "поздний бронзовый век",
        "позднего бронзового века", "поздней бронзы", "Geç Tunç Çağı", "Son Tunç Çağı",
        "Ύστερη Εποχή του Χαλκού",
    ),
    "iron age": (
        "Edad del Hierro", "Edad de Hierro", "Idade do Ferro", "âge du fer", "età del ferro",
        "Edat del Ferro", "Eisenzeit", "epoka żelaza", "epoki żelaza", "doba železná",
        "době železné", "doby železné", "железный век", "железного века", "залізна доба",
        "залізної доби", "залізний вік", "железната епоха", "Demir Çağı", "Demir Devri", "vaskor",
        "vaskori", "željezno doba", "ijzertijd", "jernalderen", "järnåldern",
        "Εποχή του Σιδήρου", "Εποχής του Σιδήρου",
    ),
    "early iron age": (
        "Hierro Antiguo", "premier âge du fer", "prima età del ferro", "Früheisenzeit",
        "frühe Eisenzeit", "frühen Eisenzeit", "раннего железного века", "ранний железный век",
        "Erken Demir Çağı", "wczesna epoka żelaza", "wczesnej epoki żelaza",
    ),
    "hallstatt": ("Hallstattzeit", "Hallstattkultur", "Hallstattien", "kultura halsztacka"),
    "la tene": ("La Tène", "Latènezeit", "Latènekultur", "laténská", "laténské", "kultura lateńska"),
    "phoenician": ("fenicio", "fenicia", "phénicien", "phénicienne", "phönizisch", "phönizische"),
    "etruscan": ("etrusco", "etrusca", "étrusque", "etruskisch", "etruskische", "etruskischen"),
    "iberian": ("época ibérica", "periodo ibérico", "poblado ibérico", "poblat ibèric"),
    "hellenistic period": (
        "época helenística", "periodo helenístico", "época helenística", "époque hellénistique",
        "période hellénistique", "età ellenistica", "periodo ellenistico", "hellenistischer Zeit",
        "hellenistische Zeit", "Hellenismus", "эллинистический период", "эллинистического периода",
        "елліністичний період", "Helenistik dönem", "Helenistik dönemde", "Helenistik döneme",
        "Helenistik Çağ", "Ελληνιστική", "ελληνιστικής περιόδου", "okres hellenistyczny",
    ),
    "roman": (
        "época romana", "periodo romano", "época romana", "período romano", "époque romaine",
        "période romaine", "gallo-romain", "gallo-romaine", "età romana", "epoca romana",
        "römische Zeit", "römischer Zeit", "Römerzeit", "römerzeitlich", "okres rzymski",
        "римский период", "римского периода", "римського часу", "Roma dönemi", "Roma döneminde",
        "Roma dönemine", "Roma Çağı", "Ρωμαϊκή περίοδος", "ρωμαϊκής περιόδου", "Romeinse tijd",
        "romersk tid",
    ),
    "late antiquity": (
        "Antigüedad Tardía", "Antiguidade Tardia", "Antiquité tardive", "tarda antichità",
        "età tardoantica", "Spätantike", "późny antyk", "поздняя античность", "поздней античности",
    ),
    "byzantine": (
        "época bizantina", "periodo bizantino", "époque byzantine", "età bizantina",
        "byzantinische Zeit", "byzantinischer Zeit", "Bizans dönemi", "Bizans döneminde",
        "Bizans dönemine", "византийский период", "византийского периода", "Βυζαντινή περίοδος",
    ),
    "early horizon": ("Horizonte Temprano",),
    "early intermediate period": (
        "Intermedio Temprano", "período Intermedio Temprano", "periodo Intermedio Temprano",
    ),
    "middle horizon": ("Horizonte Medio",),
    "late intermediate period": (
        "Intermedio Tardío", "período Intermedio Tardío", "periodo Intermedio Tardío",
    ),
    "late horizon": ("Horizonte Tardío",),
    "inca": ("época inca", "periodo inca", "período inca", "incaico", "incaica", "época incaica"),
    "wari": ("cultura Wari", "cultura Huari", "época Wari", "época Huari"),
    "moche": ("cultura Moche", "cultura Mochica", "mochica"),
    "chimu": ("cultura Chimú", "Chimú"),
    "chavin": ("cultura Chavín", "Chavín"),
    "preclassic": ("Preclásico", "Préclassique", "Präklassik", "periodo Preclásico"),
    "early preclassic": ("Preclásico Temprano",),
    "middle preclassic": ("Preclásico Medio",),
    "late preclassic": ("Preclásico Tardío",),
    "early classic": ("Clásico Temprano", "Classique ancien", "frühe Klassik"),
    "late classic": ("Clásico Tardío", "Classique récent", "späte Klassik"),
    "terminal classic": ("Clásico Terminal",),
    "postclassic": ("Posclásico", "Postclásico", "Postclassique", "Postklassik"),
    "early postclassic": ("Posclásico Temprano", "Postclásico Temprano"),
    "late postclassic": ("Posclásico Tardío", "Postclásico Tardío"),
}  # fmt: skip


def folded(text: str) -> str:
    """`text` as the period table folds a name, with the letters that do not decompose written plain."""
    return P.fold_name(C.plain_letters(text))


_FOLDED = {key: tuple(folded(form) for form in forms) for key, forms in FOREIGN.items()}


def names_period(quote: str, name: str) -> bool:
    """Whether `quote` names the period `name` (a name of the table), in English or in one of the
    words of `FOREIGN`."""
    if P.states_period(quote, name):
        return True
    text = f" {folded(quote)} "
    return any(f" {form} " in text for form in _FOLDED.get(str(P._key_of(name)), ()))


def named_in(quote: str) -> str | None:
    """The period of the longest foreign word `quote` holds, for the refusal of a year answer."""
    text = f" {folded(quote)} "
    found = [(len(f), key) for key, forms in _FOLDED.items() for f in forms if f" {f} " in text]
    return max(found)[1] if found else None


def band_year(name: str, line: Mapping[str, Any], quotes: Sequence[str]) -> int:
    """The year a period-word answer writes under D136: the edge of the band in which `name` begins
    at the site of `line`. The quote that names the period says whether it is the epoch's "late"
    phase, and with the site's type and name which monument a coarse word stands beside (D137).
    `PeriodError` for a name the table does not hold."""
    P.period_of(name)
    sentence = next((quote for quote in quotes if names_period(quote, name)), "")
    site = {
        "site_type": line["fields"]["site_type"]["stored"],
        "name": line["name"],
        "country": line["country"],
    }
    return int(EB.option(str(P._key_of(name)), site, sentence)["edge"])
