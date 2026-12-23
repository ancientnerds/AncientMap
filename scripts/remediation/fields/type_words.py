"""The words that name a canonical site type (lane wd5s, campaign of 2026-12-21).

A site_type answer rests on a quote that holds a word of the chosen type. `answers.type_stems` reads
the type's own English words, so "un asentamiento", "a broch" and "su sarnıcı" named no type and the
right answer was refused (85 reasons of the earlier lanes). `names_type` reads beside the stems:

* `TYPE_WORDS`: synonyms and words of other languages, each with the types this database files such
  a site under (the practice of the live rows: a broch is a `Minaret/tower`, a hillfort a
  `Fortress/citadel` or a `Fort`);
* the pipeline's own synonyms (`normalize_site_type`), with the site_type merge applied (D25).

The merge's aliases are no answers any more: the merged vocabulary holds one spelling per type
(`offered_types`).
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Mapping

from mechanical import site_type_merge as STM

from fields import classify as C
from pipeline.normalizers.site_type import CANONICAL_TYPES, normalize_site_type

_SETTLEMENT = ("City/town/settlement", "Village")
_FORTRESS = ("Fortress/citadel", "Fort", "Fortification")
_WATER = ("Reservoir/aqueduct/canal",)
_BURIAL = ("Necropolis/tombs complex", "Cemetery", "Burial")
_TOMB = ("Tomb", "Necropolis/tombs complex", "Burial")
_MOUND = ("Mound/tumulus", "Barrow")
_TEMPLE = ("Temple", "Temple complex", "Sanctuary")
_MEGALITH = ("Megalithic stones", "Megalithic structures", "Megalithic")
_ROCK_ART = ("Rock art", "Petroglyphs", "Rock relief/carving", "Cave Structures, Rock art")
_CAVE = ("Cave Structures", "Cave Structures, Rock art")

#: A word or phrase -> the types it names. A word of six letters or more is read with its endings
#: ("asentamientos", "Siedlungen"); a shorter one as itself or with a plural "s". One written with a
#: capital is a German noun or a name and counts only where the quote writes its capital too: "Grab"
#: is a tomb, "grab" is not. A word that is an ordinary English one or a place ("tell", "tour",
#: "column", "house", "dam", "habitat", "kent") stands here only in the phrases that name a site.
TYPE_WORDS: Mapping[str, tuple[str, ...]] = {
    # settlements
    "asentamiento": _SETTLEMENT, "poblado": _SETTLEMENT, "aldea": _SETTLEMENT, "ciudad": _SETTLEMENT,
    "cidade": _SETTLEMENT, "povoado": _SETTLEMENT, "città": _SETTLEMENT, "abitato": _SETTLEMENT,
    "insediamento": _SETTLEMENT, "habitat antique": _SETTLEMENT, "habitat groupé": _SETTLEMENT,
    "habitat fortifié": (*_SETTLEMENT, *_FORTRESS), "habitat perché": _SETTLEMENT,
    "habitat protohistorique": _SETTLEMENT, "habitat gaulois": _SETTLEMENT, "ville": _SETTLEMENT, "Siedlung": _SETTLEMENT, "boplats": _SETTLEMENT,
    "Höhensiedlung": (*_SETTLEMENT, *_FORTRESS), "Stadt": _SETTLEMENT, "osada": _SETTLEMENT,
    "osady": _SETTLEMENT, "miasto": _SETTLEMENT, "поселение": _SETTLEMENT, "поселення": _SETTLEMENT,
    "poselennia": _SETTLEMENT, "городище": (*_SETTLEMENT, *_FORTRESS), "город": _SETTLEMENT,
    "селище": _SETTLEMENT, "yerleşim": _SETTLEMENT, "yerleşme": _SETTLEMENT, "antik kent": _SETTLEMENT,
    "kenti": _SETTLEMENT, "kent kalıntı": _SETTLEMENT, "şehir": _SETTLEMENT, "höyük": (*_SETTLEMENT, "Mound/tumulus"),
    "tepe": _SETTLEMENT, "is a tell": _SETTLEMENT, "tell site": _SETTLEMENT,
    "tell settlement": _SETTLEMENT, "settlement mound": _SETTLEMENT, "telul": _SETTLEMENT, "polis": _SETTLEMENT,
    "πόλη": _SETTLEMENT, "οικισμός": _SETTLEMENT, "colonia": _SETTLEMENT, "colony": _SETTLEMENT,
    "municipium": _SETTLEMENT, "vicus": _SETTLEMENT, "oppidum": (*_SETTLEMENT, *_FORTRESS),
    "oppida": (*_SETTLEMENT, *_FORTRESS), "castro": (*_FORTRESS, *_SETTLEMENT),
    "pueblo": _SETTLEMENT, "ksar": (*_SETTLEMENT, *_FORTRESS), "crannog": _SETTLEMENT,
    "hamlet": _SETTLEMENT, "metropolis": _SETTLEMENT, "ancient capital": _SETTLEMENT,
    # strongholds
    "ciudadela": _FORTRESS, "fortaleza": _FORTRESS, "fortezza": _FORTRESS, "forteresse": _FORTRESS,
    "Festung": _FORTRESS, "Burgwall": _FORTRESS, "Ringwall": _FORTRESS, "Fliehburg": _FORTRESS,
    "Wallburg": _FORTRESS, "stronghold": _FORTRESS, "hillfort": _FORTRESS, "hill fort": _FORTRESS,
    "hill-fort": _FORTRESS, "promontory fort": _FORTRESS, "cliff castle": _FORTRESS,
    "ringfort": _FORTRESS, "castellum": _FORTRESS, "castrum": _FORTRESS, "castra": _FORTRESS,
    "Kastell": _FORTRESS, "Roman camp": _FORTRESS, "marching camp": _FORTRESS, "legionary": _FORTRESS,
    "pukara": _FORTRESS, "pucará": _FORTRESS, "pucara": _FORTRESS, "grodzisko": _FORTRESS,
    "hradiště": _FORTRESS, "földvár": _FORTRESS, "gradina": _FORTRESS, "крепость": _FORTRESS,
    "фортеця": _FORTRESS, "kale": _FORTRESS, "kalesi": _FORTRESS, "hisar": _FORTRESS,
    "acropolis": _FORTRESS, "ακρόπολη": _FORTRESS, "alcazaba": _FORTRESS,
    "nuraghe": (*_FORTRESS, "Minaret/tower"), "Dun": _FORTRESS, "a dun": _FORTRESS,
    "castillo": ("Castle/palace",), "castelo": ("Castle/palace",), "castello": ("Castle/palace",),
    "château": ("Castle/palace",), "Burg": ("Castle/palace",), "zamek": ("Castle/palace",),
    "palacio": ("Castle/palace", "Palace"), "palazzo": ("Castle/palace", "Palace"),
    "palais": ("Castle/palace", "Palace"), "Palast": ("Castle/palace", "Palace"),
    "muralla": ("Wall",), "murallas": ("Wall",), "Stadtmauer": ("Wall",), "city wall": ("Wall",),
    "rempart": ("Wall", *_FORTRESS), "enceinte": ("Wall", *_FORTRESS), "sur duvarı": ("Wall",),
    # towers and gates
    "broch": ("Minaret/tower", "Fort"), "tower": ("Minaret/tower",), "torre": ("Minaret/tower",),
    "tour de guet": ("Minaret/tower",), "tour romaine": ("Minaret/tower",),
    "tour antique": ("Minaret/tower",), "une tour": ("Minaret/tower",), "Turm": ("Minaret/tower",), "kule": ("Minaret/tower",),
    "lighthouse": ("Minaret/tower",), "pharos": ("Minaret/tower",), "faro": ("Minaret/tower",),
    "talayot": ("Minaret/tower", "Megalithic structures"), "arch": ("Gate/archway/bridge",),
    "arco": ("Gate/archway/bridge",), "kemer": (*_WATER, "Aqueduct", "Gate/archway/bridge"),
    "Tor": ("Gate/archway/bridge",), "porte": ("Gate/archway/bridge",),
    "puente": ("Bridge", "Gate/archway/bridge"), "ponte": ("Bridge", "Gate/archway/bridge"),
    "pont": ("Bridge", "Gate/archway/bridge"), "Brücke": ("Bridge", "Gate/archway/bridge"),
    "köprü": ("Bridge", "Gate/archway/bridge"),
    # worship
    "templo": _TEMPLE, "tempio": _TEMPLE, "tapınak": _TEMPLE, "храм": _TEMPLE, "ναός": _TEMPLE,
    "świątynia": _TEMPLE, "shrine": (*_TEMPLE, "Sacred site"), "santuario": (*_TEMPLE, "Sacred site"),
    "sanctuaire": (*_TEMPLE, "Sacred site"), "Heiligtum": (*_TEMPLE, "Sacred site"),
    "nymphaeum": ("Monument", "Sanctuary", "Bath"), "huaca": (*_TEMPLE, "Pyramid complex"),
    "Wat": ("Temple complex", "Temple"), "stupa": ("Temple complex", "Monastery", "Religious"),
    "pagoda": ("Temple complex", "Temple"), "vihara": ("Monastery", "Temple complex"),
    "synagogue": ("Religious",), "basilica": ("Church/cathedral",), "iglesia": ("Church/cathedral",),
    "chiesa": ("Church/cathedral",), "église": ("Church/cathedral",), "igreja": ("Church/cathedral",),
    "Kirche": ("Church/cathedral",), "kilise": ("Church/cathedral",), "chapel": ("Church/cathedral",),
    "церковь": ("Church/cathedral",), "monasterio": ("Monastery",), "monastero": ("Monastery",),
    "monastère": ("Monastery",), "Kloster": ("Monastery",), "manastır": ("Monastery",),
    "abbey": ("Monastery",), "priory": ("Monastery",), "cami": ("Mosque",), "mezquita": ("Mosque",),
    # the dead
    "necrópolis": _BURIAL, "necropoli": _BURIAL, "nécropole": _BURIAL, "Nekropole": _BURIAL,
    "nekropol": _BURIAL, "некрополь": _BURIAL, "burial ground": _BURIAL, "graveyard": _BURIAL,
    "Gräberfeld": _BURIAL, "могильник": _BURIAL, "cmentarzysko": _BURIAL, "catacomb": _BURIAL,
    "hypogeum": _TOMB, "mausoleum": _TOMB, "mausoleo": _TOMB, "tumba": _TOMB, "tomba": _TOMB,
    "tombe": _TOMB, "tombeau": _TOMB, "sepulcro": _TOMB, "sepulchre": _TOMB, "Grab": _TOMB, "Grabbau": _TOMB, "enterramiento": _BURIAL + ("Tomb",),
    "mezar": _TOMB, "chullpa": _TOMB, "tholos": _TOMB, "grave": _TOMB, "sarcophagus": _TOMB,
    "kurgan": _MOUND, "курган": _MOUND, "túmulo": _MOUND, "tumulo": _MOUND, "Grabhügel": _MOUND,
    "Hügelgrab": _MOUND, "kopiec": _MOUND, "tümülüs": _MOUND, "barrow": _MOUND,
    # standing stones
    "menhir": ("Standing stone", *_MEGALITH), "monolith": ("Standing stone", *_MEGALITH),
    "stone row": ("Megalithic stones", "Standing stone"), "alignment": ("Megalithic stones",),
    "alignement": ("Megalithic stones",), "cromlech": ("Stone circle", "Dolmen", *_MEGALITH),
    "Steinkreis": ("Stone circle",), "cercle de pierres": ("Stone circle",),
    "anta": ("Dolmen", *_MEGALITH), "Hünengrab": ("Dolmen", *_MEGALITH, "Tomb"),
    "Großsteingrab": ("Dolmen", *_MEGALITH, "Tomb"), "allée couverte": ("Dolmen", *_MEGALITH, "Tomb"),
    "hunebed": ("Dolmen", *_MEGALITH, "Tomb"), "quoit": ("Dolmen", *_MEGALITH),
    "passage grave": ("Tomb", "Dolmen", *_MEGALITH), "chambered": ("Tomb", "Cairn", *_MEGALITH),
    "court tomb": ("Tomb", *_MEGALITH), "standing stones": ("Standing stone", "Megalithic stones"),
    # rock and cave
    "cueva": _CAVE, "caverna": _CAVE, "gruta": _CAVE, "grotta": _CAVE, "grotte": _CAVE,
    "Höhle": _CAVE, "mağara": _CAVE, "пещера": _CAVE, "печера": _CAVE, "jaskinia": _CAVE,
    "rock shelter": _CAVE, "rockshelter": _CAVE, "abri": _CAVE, "abrigo": _CAVE, "riparo": _CAVE,
    "σπήλαιο": _CAVE, "arte rupestre": _ROCK_ART, "pinturas rupestres": _ROCK_ART,
    "petroglifo": _ROCK_ART, "pétroglyphe": _ROCK_ART, "rock painting": _ROCK_ART,
    "rock carving": _ROCK_ART, "rock engraving": _ROCK_ART, "Felsbild": _ROCK_ART,
    "pictograph": _ROCK_ART, "rock-cut": ("Rock relief/carving", "Cave Structures", *_TOMB),
    "geoglyph": ("Geoglyphs",), "geoglifo": ("Geoglyphs",),
    # ways, water, works
    "calzada": ("Road/avenue/trackway",), "calçada": ("Road/avenue/trackway",),
    "Roman road": ("Road/avenue/trackway",), "voie romaine": ("Road/avenue/trackway",),
    "Römerstraße": ("Road/avenue/trackway",), "via romana": ("Road/avenue/trackway",),
    "causeway": ("Road/avenue/trackway",), "trackway": ("Road/avenue/trackway",),
    "cistern": _WATER, "cisterna": _WATER, "citerne": _WATER, "Zisterne": _WATER,
    "sarnıç": _WATER, "sarnıcı": _WATER, "stepwell": ("Well", *_WATER), "ancient dam": _WATER, "Roman dam": _WATER,
    "is a dam": _WATER, "was a dam": _WATER, "gravity dam": _WATER, "masonry dam": _WATER,
    "baraj": _WATER, "presa": _WATER, "barrage": _WATER, "acueducto": (*_WATER, "Aqueduct"),
    "acquedotto": (*_WATER, "Aqueduct"), "aqueduc": (*_WATER, "Aqueduct"),
    "Aquädukt": (*_WATER, "Aqueduct"), "aqueduto": (*_WATER, "Aqueduct"), "qanat": _WATER,
    "dyke": ("Earthwork",), "dike": ("Earthwork",), "cursus": ("Earthwork",),
    "enclosure": ("Earthwork",), "causewayed": ("Earthwork",), "linear ditch": ("Earthwork",),
    "cantera": ("Mine/quarry",), "carrière": ("Mine/quarry",), "cava": ("Mine/quarry",),
    "Steinbruch": ("Mine/quarry",), "Bergwerk": ("Mine/quarry",), "flint mine": ("Mine/quarry",),
    "puerto": ("Harbor", "Port"), "porto": ("Harbor", "Port"), "harbour": ("Harbor", "Port"),
    "Hafen": ("Harbor", "Port"), "liman": ("Harbor", "Port"), "kiln": ("Infrastructure",),
    # houses, baths, spectacles, monuments
    "farmstead": ("Residence/villa/farmhouse",), "farmhouse": ("Residence/villa/farmhouse",),
    "domus": ("Residence/villa/farmhouse",), "house of": ("Residence/villa/farmhouse",),
    "Roman house": ("Residence/villa/farmhouse",), "a house": ("Residence/villa/farmhouse",),
    "town house": ("Residence/villa/farmhouse",), "courtyard house": ("Residence/villa/farmhouse",),
    "roundhouse": ("Residence/villa/farmhouse",), "longhouse": ("Residence/villa/farmhouse",),
    "casa": ("Residence/villa/farmhouse",), "Gutshof": ("Residence/villa/farmhouse",),
    "villa rustica": ("Residence/villa/farmhouse",), "thermae": ("Bath",), "termas": ("Bath",),
    "terme romane": ("Bath",), "terme di": ("Bath",), "thermes": ("Bath",), "Thermen": ("Bath",), "hamam": ("Bath",),
    "bathhouse": ("Bath",), "teatro": ("Theatre",), "théâtre": ("Theatre",), "tiyatro": ("Theatre",),
    "odeon": ("Theatre",), "odeion": ("Theatre",), "bouleuterion": ("Forum", "Theatre", "Monument"),
    "anfiteatro": ("Amphitheatre",), "amphitheater": ("Amphitheatre",),
    "amphithéâtre": ("Amphitheatre",), "hippodrome": ("Stadium",), "circus": ("Stadium",),
    "agora": ("Forum",), "ball court": ("Monument",), "treasury": ("Monument",),
    "Column of": ("Monument",), "the column of": ("Monument",), "triumphal column": ("Monument",), "victory column": ("Monument",),
    "commemorative column": ("Monument",), "honorific column": ("Monument",), "columna": ("Monument",), "stele": ("Monument", "Inscription"),
    "stela": ("Monument", "Inscription"), "estela": ("Monument", "Inscription"),
    "obelisk": ("Monument",), "trophy": ("Monument",), "trophaeum": ("Monument",),
    "pirámide": ("Pyramid complex",), "piramide": ("Pyramid complex",), "piramit": ("Pyramid complex",),
    "pyramide": ("Pyramid complex",), "ziggurat": ("Temple complex", "Pyramid complex"),
}  # fmt: skip
#: A word at least this long is read with whatever ending its language adds.
_WITH_ENDINGS = 6


@functools.cache
def _merged() -> Mapping[str, str]:
    return {alias: merge.target for alias, merge in STM.load_map().merges.items()}


def merged_into(site_type: str) -> str | None:
    """The type a merged alias is written as (D25), or None for a type that is no alias."""
    return _merged().get(site_type)


@functools.cache
def offered_types() -> tuple[str, ...]:
    """The canonical types an answer may give: the vocabulary without the merged aliases."""
    return tuple(name for name in CANONICAL_TYPES if name not in _merged())


def folded(text: str) -> str:
    return C.fold(C.plain_letters(text), keep_parentheses=True)


#: "Tell Brak", "Tell el-Amarna": a settlement mound by its name, never "tell us".
_TELL = re.compile(r"(?<!\w)Tell (?:(?:al|el|es|as|er|et)[- ])?[A-Z]")


def _plain(text: str) -> str:
    """`text` without accents and with its case, for the words that count only capitalised."""
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", C.plain_letters(text))
        if not unicodedata.combining(c)
    )


def _pattern(word: str) -> tuple[bool, re.Pattern[str]]:
    """Whether `word` is read in the quote's own case, and its pattern."""
    cased = word[0].isupper()
    key = _plain(word) if cased else folded(word)
    ending = r"\w*" if len(key) >= _WITH_ENDINGS else "s?"
    return cased, re.compile(rf"(?<!\w){re.escape(key)}{ending}(?!\w)")


@functools.cache
def _words_of(site_type: str) -> tuple[tuple[bool, re.Pattern[str]], ...]:
    return tuple(_pattern(word) for word, types in TYPE_WORDS.items() if site_type in types)


def names_type(quote: str, site_type: str) -> bool:
    """Whether a word of `quote` is one this database files under `site_type`: a word of
    `TYPE_WORDS`, or one the pipeline's normaliser reads as the type."""
    text, cased = folded(quote), _plain(quote)
    if any(word.search(cased if own_case else text) for own_case, word in _words_of(site_type)):
        return True
    if site_type in _SETTLEMENT and _TELL.search(cased):
        return True
    words = text.split()
    for size in (1, 2, 3):
        for start in range(len(words) - size + 1):
            read = normalize_site_type(" ".join(words[start : start + size]))
            if read in CANONICAL_TYPES and (merged_into(read) or read) == site_type:
                return True
    return False
