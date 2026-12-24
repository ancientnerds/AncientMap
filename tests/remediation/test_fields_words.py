"""The machine checks of lane wd5s that refused right answers before (campaign of 2026-12-21).

Synonyms and foreign words for a site type, period names in other languages, letters that do not
decompose (`ı`, `ø`, `ł`), other names on record, grid references (OSGB, UTM), and the hosts that are
no source of a point. Offline; the examples are the quotes the earlier lanes' answers carried.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

from fields import answers as A  # noqa: E402
from fields import classify as C  # noqa: E402
from fields import grids as G  # noqa: E402
from fields import period_words as PW  # noqa: E402
from fields import rule as R  # noqa: E402
from fields import type_words as TY  # noqa: E402
from mechanical import site_type_merge as STM  # noqa: E402

from pipeline import periods as P  # noqa: E402
from pipeline.normalizers.site_type import CANONICAL_TYPES  # noqa: E402
from tests.remediation import test_fields_handoff as TH  # noqa: E402

OPEN = R.OPEN_FIELDS
PAGE = "https://example.org/record/1"


def line(**over: Any) -> dict[str, Any]:
    out = TH.classified_line(TH.A_ID, "Fulham Palace", "England", ["period_start"])
    for field in C.FIELDS:
        out["fields"][field] = {**out["fields"][field], "stored": None}
    out["fields"]["coordinates"]["stored"] = "53.8, -1.0"
    out["fields"]["country"] = {
        "stored": "England", "status": "STORED", "reason": "r", "flags": [],
        "evidence": {"spellings": ["England", "Peru", "Türkiye", "Wales"]},
    }  # fmt: skip
    out["aliases"] = []
    for key, value in over.items():
        if key in out["fields"]:
            out["fields"][key]["stored"] = value
        else:
            out[key] = value
    out["country"] = out["fields"]["country"]["stored"]
    return out


def check(field: str, quote: str, value: Any = None, decision: str = "replace", *,
          url: str = PAGE, rule: R.Rule = OPEN, period_rule: str | None = R.D136,
          on: dict[str, Any] | None = None, **more: Any) -> Any:  # fmt: skip
    block = {"decision": decision, "value": value, "reasoning": "r",
             "quotes": [{"url": url, "quote": quote}], **more}  # fmt: skip
    text = json.dumps({"fields": {field: block}})
    return A.check_shape(text, [field], on or line(), rule, period_rule)[field]


# ------------------------------------------------------------------------------ site types
class TestTheTypeWords:
    @pytest.mark.parametrize(
        ("quote", "site_type"),
        [
            ("Dun Carloway is a broch on Lewis", "Minaret/tower"),
            ("yapı bir su sarnıcıdır", "Reservoir/aqueduct/canal"),
            ("un asentamiento prehispánico", "City/town/settlement"),
            ("la ciudadela de barro", "Fortress/citadel"),
            ("ранньослов'янське поселення", "City/town/settlement"),
            ("a hillfort of the Iron Age", "Fortress/citadel"),
            ("remains of a hillfort", "Fort"),
            ("eine Fliehburg bei Dorf", "Fortress/citadel"),
            ("the ancient agora", "Forum"),
            ("the odeon of the city", "Theatre"),
            ("a kurgan field", "Mound/tumulus"),
            ("la nécropole punique", "Necropolis/tombs complex"),
            ("the oppidum of the Aedui", "City/town/settlement"),
            ("Boplats från yngre bronsålder", "City/town/settlement"),
            ("ein punischer Grabbau", "Tomb"),
            ("un enterramiento colectivo", "Necropolis/tombs complex"),
        ],
    )
    def test_a_synonym_or_a_foreign_word_names_the_type(self, quote: str, site_type: str) -> None:
        assert not isinstance(check("site_type", quote, site_type), str)

    def test_a_word_of_another_type_does_not(self) -> None:
        said = check("site_type", "the ancient agora", "Temple")
        assert "no quote holds a word of 'Temple'" in said

    def test_a_word_inside_a_longer_one_does_not(self) -> None:
        assert not TY.names_type("the campaign of 1923", "Fortress/citadel")  # not "camp"

    @pytest.mark.parametrize(
        ("quote", "site_type"),
        [
            ("The site lies in Kent.", "City/town/settlement"),
            ("Historians tell us little.", "City/town/settlement"),
            ("the natural habitat of the ibex", "City/town/settlement"),
            ("a tour of the site starts at 9", "Minaret/tower"),
            ("the museum houses the finds", "Residence/villa/farmhouse"),
            ("listed in the last column", "Monument"),
            ("flooded by the Keban Dam", "Reservoir/aqueduct/canal"),
            ("looters grab what they find", "Tomb"),
        ],
    )
    def test_an_ordinary_english_word_names_no_type(self, quote: str, site_type: str) -> None:
        assert "no quote holds a word" in str(check("site_type", quote, site_type))

    @pytest.mark.parametrize(
        ("quote", "site_type"),
        [
            ("Tell Brak was excavated", "City/town/settlement"),
            ("Tell el-Amarna", "City/town/settlement"),
            ("the site is a tell", "City/town/settlement"),
            ("Antik kent, tiyatrosuyla", "City/town/settlement"),
            ("une tour romaine", "Minaret/tower"),
            ("the House of the Faun", "Residence/villa/farmhouse"),
            ("the Column of Marcian", "Monument"),
            ("ein Grab der Eisenzeit", "Tomb"),
        ],
    )
    def test_the_same_word_in_its_phrase_does(self, quote: str, site_type: str) -> None:
        assert not isinstance(check("site_type", quote, site_type), str)

    def test_the_older_rules_read_the_stems_only(self) -> None:
        said = check("site_type", "the ancient agora", "Forum", rule=R.RECHECK, period_rule=None)
        assert "no quote holds a word" in said

    def test_a_merged_alias_is_refused_with_its_target(self) -> None:
        said = check("site_type", "a settlement of the Bronze Age", "Settlement")
        assert "'City/town/settlement'" in said

    def test_the_offered_types_are_the_canonical_ones_without_the_merged(self) -> None:
        offered = set(TY.offered_types())
        merged = set(STM.load_map().merges)
        assert offered == set(CANONICAL_TYPES) - merged
        assert merged and "Fort" in offered

    def test_every_word_leads_to_an_offered_type(self) -> None:
        offered = set(TY.offered_types())
        for word, types in TY.TYPE_WORDS.items():
            assert types and set(types) <= offered, word


# ------------------------------------------------------------------------------ period names
class TestThePeriodWords:
    @pytest.mark.parametrize(
        ("quote", "name"),
        [
            ("del periodo Intermedio Tardío", "late intermediate period"),
            ("ocupado en el Horizonte Medio", "middle horizon"),
            ("poblado de la Edad del Bronce", "bronze age"),
            ("village du Néolithique final", "late neolithic"),
            ("Siedlung der Jungsteinzeit", "neolithic"),
            ("eine Höhensiedlung der Eisenzeit", "iron age"),
            ("osada z epoki żelaza", "iron age"),
            ("поселение бронзового века", "bronze age"),
            ("Helenistik dönemde kurulan", "hellenistic period"),
            ("an Eneolithic settlement", "chalcolithic"),
            ("an Iron Age hillfort", "iron age"),
        ],
    )
    def test_a_name_in_another_language_is_the_period(self, quote: str, name: str) -> None:
        assert PW.names_period(quote, name)

    def test_the_foreign_words_are_the_tables_keys(self) -> None:
        for key in PW.FOREIGN:
            assert key in P.PERIODS

    def test_no_form_names_two_periods(self) -> None:
        seen: dict[str, str] = {}
        for key, forms in PW.FOREIGN.items():
            for form in forms:
                assert seen.setdefault(PW.folded(form), key) == key, form

    @pytest.mark.parametrize(
        ("name", "quotes"),
        [
            ("roman", ["villa romana", "ponte romano", "villa romaine", "théâtre romain", "Romeinse villa",
                       "römischer Gutshof", "ein römisches Kastell", "Roma tiyatrosu", "римская вилла",
                       "римський табір", "rzymska willa", "romersk villa", "ρωμαϊκή έπαυλη"]),
            ("lower palaeolithic", ["Yacimiento del Paleolítico Inferior", "Paléolithique inférieur",
                                    "Paleolitico inferiore", "ein altpaläolithischer Fundplatz",
                                    "нижнего палеолита", "Alt Paleolitik"]),
            ("lower paleolithic", ["Yacimiento del Paleolítico Inferior"]),
            ("late iron age", ["segunda Edad del Hierro", "second âge du Fer", "jüngeren Eisenzeit",
                               "seconda età del ferro", "Segunda Idade do Ferro", "späte Eisenzeit"]),
            ("late bronze age", ["tarda età del bronzo", "Edad del Bronce Final", "âge du Bronze récent",
                                 "spätbronzezeitliche Siedlung", "Geç Tunç Çağı", "поздней бронзы",
                                 "Boplats från yngre bronsålder"]),
            ("late roman", ["villa tardorromana", "fortezza tardoromana", "spätrömisches Kastell",
                            "позднеримская крепость", "Bas-Empire", "villa romana tardía"]),
            ("medieval", ["castillo medieval", "village médiéval", "borgo medievale",
                          "mittelalterliche Burg", "средневековая крепость", "średniowieczny gród"]),
            ("early medieval", ["necrópolis altomedieval", "habitat du haut Moyen Âge",
                                "frühmittelalterlicher Burgwall", "insediamento altomedievale",
                                "раннесредневековое городище", "wczesnośredniowieczne grodzisko"]),
            ("middle ages", ["Burg des Mittelalters", "castillo de la Edad Media", "Moyen Âge"]),
            ("neolithic", ["necrópolis neolítica", "neolithische Siedlung", "tombe néolithique",
                           "неолитическое поселение", "jüngeren Steinzeit"]),
            ("iron age", ["eisenzeitliche Höhensiedlung"]),
            ("bronze age", ["bronzezeitlicher Grabhügel", "из бронзаног доба", "naselje iz bronzanog doba",
                            "iz brončanog doba", "u brončanom dobu", "Tunç Çağından", "Tunç Çağı'nda",
                            "aux âges du Bronze et du Fer", "в бронзовом веке"]),
            ("iron age", ["iz gvozdenog doba", "из гвозденог доба", "iz željeznog doba", "Demir Çağında",
                          "у залізному віці", "στην Εποχή του Σιδήρου"]),
            ("early bronze age", ["İlk Tunç Çağından", "Πρώιμης Εποχής του Χαλκού"]),
            ("late bronze age", ["Siedlung der Urnenfelderzeit", "kasnog brončanog doba",
                                 "касног бронзаног доба", "Geç Tunç Çağından",
                                 "It was inhabited briefly during the late Nordic Bronze Age",
                                 "de finals de l'edat del bronze i l'edat del ferro"]),
            ("late roman", ["a late imperial Roman bridge", "in die späte Kaiserzeit datiert"]),
            ("prehistoric", ["yacimiento prehistórico", "sito preistorico", "grotte préhistorique",
                             "prähistorische Siedlung", "vorgeschichtlicher Grabhügel",
                             "povoado pré-histórico", "tarih öncesi yerleşim", "προϊστορικός οικισμός",
                             "доисторическое поселение", "доісторичне поселення", "праисторијско насеље",
                             "praistorijsko naselje", "prapovijesna gradina", "osada prehistoryczna",
                             "a site of Prehistory"]),
            ("prehistory", ["yacimiento prehistórico"]),
            ("late prehistoric", ["la Prehistoria Reciente", "a late prehistoric enclosure"]),
            ("mycenaean", ["Μυκηναϊκός τάφος", "tumba micénica", "tomba micenea", "tombe mycénienne",
                           "mykenisches Grab", "Miken dönemi"]),
            ("minoan", ["μινωική έπαυλη", "villa minoica", "villa minoenne", "minoische Villa"]),
            ("late minoan", ["Υστερομινωική έπαυλη"]),
            ("classical", ["κλασικής περιόδου", "της κλασσικής εποχής", "των κλασικών χρόνων"]),
            ("archaic greece", ["αρχαϊκός ναός", "from the archaic period on", "two archaic temples",
                                "seit archaischer Zeit"]),
            ("hittite", ["Hitit dönemi", "ciudad hitita", "città ittita", "hethitische Stadt",
                         "cité hittite", "хеттский город"]),
            ("nuragic", ["villaggio nuragico"]),
            ("inca", ["sitio de la época incásica"]),
            ("roman", ["terme romane", "rimska vila", "castru roman"]),
            ("late middle ages", ["a late medieval castle", "castillo bajomedieval"]),
        ],
    )  # fmt: skip
    def test_the_adjectives_and_phases_a_register_uses(self, name: str, quotes: list[str]) -> None:
        assert [q for q in quotes if not PW.names_period(q, name)] == []

    def test_what_only_looks_like_a_period(self) -> None:
        assert not PW.names_period("une église romane", "roman")  # Romanesque
        assert not PW.names_period("un sito vicino a Roma", "roman")
        assert not PW.names_period("nécropole pré-romaine", "roman")
        assert not PW.names_period("în România", "roman")
        assert not PW.names_period("κλασικό παράδειγμα", "classical")  # a classic example
        assert not PW.names_period("ruinas de Micenas", "mycenaean")
        assert not PW.names_period("dobro bronzano ogledalo", "bronze age")  # a mirror

    def test_a_refused_answer_names_the_period_the_quote_names(self) -> None:
        said = check("period_start", "villa tardorromana", period_name="roman")
        assert "'late roman'" in said

    @pytest.mark.parametrize(
        ("quote", "names"),
        [
            ("a Middle to Late Bronze Age enclosure", ["middle bronze age", "late bronze age", "bronze age"]),
            ("Early to Late Iron Age settlement", ["early iron age", "late iron age", "iron age"]),
            ("Early, Middle and Late Neolithic pits",
             ["early neolithic", "middle neolithic", "late neolithic", "neolithic"]),
            ("a Middle/Late Bronze Age town", ["middle bronze age"]),
            ("a Middle–Late Bronze Age town", ["middle bronze age"]),
            ("Middle & Late Preclassic mounds", ["middle preclassic", "late preclassic"]),
            ("Early to Late Classic", ["early classic", "late classic"]),
            ("a Late to Terminal Classic palace", ["late classic", "terminal classic"]),
            ("a mid-to-late Iron Age farmstead", ["late iron age", "iron age"]),
            ("Early and Late Intermediate Period", ["early intermediate period"]),
            ("Late Bronze and Early Iron Age", ["late bronze age", "early iron age", "bronze age"]),
            ("Middle to Late Bronze/Early Iron Age", ["middle bronze age"]),
            ("Bronce Medio y Final", ["middle bronze age", "late bronze age"]),
            ("del Neolítico Medio-Final", ["middle neolithic", "late neolithic"]),
            ("Edad del Bronce Antiguo, Medio y Final", ["bronze age", "middle bronze age"]),
            ("Bronze moyen et final", ["middle bronze age", "late bronze age"]),
            ("Bronzo medio e recente", ["middle bronze age", "late bronze age"]),
            ("Clásico Temprano y Tardío", ["early classic", "late classic"]),
            ("Früh- und Spätbronzezeit", ["early bronze age", "late bronze age"]),
            ("Früh-, Mittel- und Spätbronzezeit", ["early bronze age", "middle bronze age"]),
            ("mittleren und späten Bronzezeit", ["middle bronze age", "bronze age"]),
            ("der älteren und jüngeren Eisenzeit", ["early iron age", "late iron age", "iron age"]),
            ("Bronze- und Eisenzeit", ["bronze age", "iron age"]),
            ("premier et second âge du Fer", ["early iron age", "late iron age", "iron age"]),
            ("Alta y Baja Edad Media", ["early medieval", "late middle ages", "middle ages"]),
            ("Orta ve Geç Tunç Çağı", ["middle bronze age", "late bronze age", "bronze age"]),
            ("средней и поздней бронзы", ["middle bronze age", "late bronze age"]),
            ("Μέσης και Ύστερης Εποχής του Χαλκού", ["middle bronze age", "bronze age"]),
            ("the Early and Middle Bronze Ages", ["early bronze age", "middle bronze age"]),
            ("during the Bronze and Iron Ages", ["bronze age", "iron age"]),
            ("vom frühen bis in die späte Bronzezeit", ["early bronze age", "late bronze age"]),
            ("von der mittleren zur späten Bronzezeit", ["middle bronze age", "late bronze age"]),
            ("premier et le second âge du fer", ["early iron age", "late iron age"]),
        ],
    )  # fmt: skip
    def test_a_span_of_phases_names_each_of_them(self, quote: str, names: list[str]) -> None:
        assert [name for name in names if not PW.names_period(quote, name)] == []

    def test_a_phase_without_a_span_stays_itself(self) -> None:
        assert PW._clauses("the late Middle Ages, and later. Early") == (
            "late middle ages", "and later", "early", )  # fmt: skip
        assert not PW.names_period("the Late Bronze Age and later", "middle bronze age")
        assert not PW.names_period("walls of bronze and iron", "bronze age")
        assert not PW.names_period("built early in the Late Bronze Age", "early bronze age")

    def test_the_other_period_is_not_named(self) -> None:
        assert not PW.names_period("Siedlung der Jungsteinzeit", "bronze age")


class TestTheBandOfAWord:
    """D136 with D137: the edge of the band in which the epoch begins in the site's country."""

    def dated(self, quote: str, name: str, **over: Any) -> Any:
        return check("period_start", quote, period_name=name, on=line(**over))

    def test_the_word_writes_the_edge_and_not_the_start(self) -> None:
        got = self.dated("an Iron Age hillfort", "iron age")
        assert (got.value, got.period_name) == ("-1500", "iron age")

    def test_the_bare_bronze_age_is_an_answer_again(self) -> None:
        got = self.dated("a Bronze Age settlement", "bronze age")
        assert got.value == str(PW.band_year("bronze age", line(), ["a Bronze Age settlement"]))
        assert "D111" in check("period_start", "a Bronze Age settlement", rule=R.RECHECK,
                               period_rule=None, period_name="bronze age")  # fmt: skip

    def test_the_copper_stone_age_is_the_chalcolithic(self) -> None:
        quote = "Jedoch gab es schon seit der Kupfersteinzeit einheimische Siedlungen"
        dated = self.dated(quote, "chalcolithic", country="Italy")
        assert dated.value == self.dated("a Chalcolithic village", "chalcolithic", country="Italy").value

    def test_spaetkeltisch_is_the_la_tene_time_and_keltisch_alone_no_epoch(self) -> None:
        assert self.dated("an der Stelle eines spätkeltischen Gehöftes", "la tene", country="Germany").value == "-500"
        assert isinstance(self.dated("ein keltisches Gehöft", "la tene", country="Germany"), str)

    def test_a_coarse_word_goes_to_the_oldest_band(self) -> None:
        assert self.dated("a prehistoric settlement", "prehistoric").value == "-4501"

    def test_a_coarse_word_beside_a_monument_type_takes_the_types_epoch(self) -> None:
        stone = self.dated("a prehistoric stone circle", "prehistoric")
        assert int(stone.value) == PW.band_year("neolithic", line(), ["x"])

    @pytest.mark.parametrize(
        ("country", "name", "english", "foreign"),
        [
            ("Spain", "copper age", "The late Copper Age settlement",
             "Poblado de la Edad del Cobre Final"),
            ("Spain", "chalcolithic", "a late Chalcolithic settlement",
             "Poblado del Calcolítico Final"),
            ("Italy", "chalcolithic", "a late Chalcolithic settlement", "insediamento tardo eneolitico"),
            ("Germany", "copper age", "a late Copper Age settlement", "Siedlung der späten Kupferzeit"),
            ("Bulgaria", "chalcolithic", "a late Chalcolithic settlement", "поздний энеолит"),
            ("Türkiye", "chalcolithic", "a late Chalcolithic settlement", "Geç Kalkolitik yerleşim"),
            ("France", "chalcolithic", "a late Chalcolithic settlement", "le Chalcolithique récent"),
            ("Spain", "copper age", "a Copper Age settlement", "Poblado de la Edad del Cobre"),
        ],
    )  # fmt: skip
    def test_a_late_phase_is_one_band_in_every_language(
        self, country: str, name: str, english: str, foreign: str
    ) -> None:
        twin = self.dated(english, name, country=country)
        assert self.dated(foreign, name, country=country).value == twin.value
        if "late" in english:
            whole = self.dated(f"a {name} site", name, country=country).value
            assert (twin.value == whole) is (country == "Türkiye")  # its Copper Age ends early
            by_name = self.dated(foreign, f"late {name}", country=country)
            assert by_name.value == twin.value

    @pytest.mark.parametrize(
        ("name", "quote"),
        [
            ("bronze age", "tarda età del bronzo"),
            ("bronze age", "a Late Bronze Age settlement"),
            ("iron age", "eine Siedlung der jüngeren Eisenzeit"),
            ("neolithic", "village du Néolithique final"),
            ("prehistory", "a late prehistoric village"),
        ],
    )
    def test_the_wider_word_is_refused_where_the_table_holds_the_late_phase(
        self, name: str, quote: str
    ) -> None:
        said = self.dated(quote, name, country="Italy")
        late = "late prehistoric" if name == "prehistory" else f"late {name}"
        assert f"{late!r}" in str(said)
        assert not isinstance(self.dated(quote, late, country="Italy"), str)

    @pytest.mark.parametrize(
        ("country", "quote", "name", "year"),
        [
            ("England", "occupied from the Middle to Late Bronze Age", "bronze age", "-3000"),
            (
                "England",
                "occupied from the Middle to Late Bronze Age",
                "middle bronze age",
                "-1500",
            ),
            ("England", "Early to Late Iron Age settlement", "iron age", "-1500"),
            ("England", "Early to Late Iron Age settlement", "early iron age", "-1500"),
            ("Greece", "Middle and Late Bronze Age town", "bronze age", "-4500"),
            ("Spain", "Bronce Medio y Final", "middle bronze age", "-3000"),
            ("Türkiye", "a Middle to Late Chalcolithic mound", "chalcolithic", "-4500"),
        ],
    )
    def test_a_span_is_dated_by_the_phase_it_begins_with(
        self, country: str, quote: str, name: str, year: str
    ) -> None:
        assert self.dated(quote, name, country=country).value == year

    @pytest.mark.parametrize(
        ("country", "quote", "epoch", "year"),
        [
            ("Croatia", "dating back to late La Tène culture", "la tene", "-500"),
            ("Germany", "in der Spätlatènezeit angelegt", "la tene", "-500"),
            ("France", "oppidum de La Tène finale", "la tene", "-500"),
            ("Germany", "Fürstensitz der Späthallstattzeit", "hallstatt", "-1500"),
            ("France", "a late Hallstatt princely seat", "hallstatt", "-1500"),
            ("France", "du Hallstatt final", "hallstatt", "-1500"),
            ("England", "a late Saxon burh", "saxon", "500"),
        ],
    )
    def test_a_late_phase_with_a_start_of_its_own(
        self, country: str, quote: str, epoch: str, year: str
    ) -> None:
        for name in (epoch, f"late {epoch}"):
            assert self.dated(quote, name, country=country).value == year

    def test_late_medieval_is_the_late_middle_ages(self) -> None:
        for quote in (
            "a late medieval castle",
            "spätmittelalterliche Burg",
            "castillo medieval tardío",
        ):
            assert self.dated(quote, "late medieval").value == "1000"
            assert "'late middle ages'" in self.dated(quote, "medieval")
        assert "'late middle ages'" in self.dated("castillo bajomedieval", "medieval")

    def test_a_coarse_word_of_another_language_takes_the_monument_type(self) -> None:
        assert self.dated("a dolmen, prähistorisch", "prehistoric").value == "-4500"
        for quote in ("sepulcro prehistórico", "tarih öncesi mezar", "προϊστορικός τάφος"):
            assert self.dated(quote, "prehistoric").value == "-4501"
            typed = self.dated(quote, "prehistoric", site_type="Stone circle")
            assert typed.value == "-4500"

    def test_a_late_word_of_another_clause_or_mention_says_nothing(self) -> None:
        for quote in (
            "from the Bronze Age to the Late Bronze Age",
            "poblado de la Edad del Bronce. Final del recorrido",
        ):
            assert not isinstance(self.dated(quote, "bronze age"), str), quote

    def test_a_late_phase_no_quote_names_is_refused(self) -> None:
        assert "no quote names" in self.dated("Edad del Cobre, 3 fases", "late copper age")

    def test_a_name_in_another_language_dates(self) -> None:
        got = self.dated("eine Siedlung der Eisenzeit", "iron age", country="Germany")
        assert int(got.value) == PW.band_year("iron age", line(country="Germany"), ["x"])

    def test_a_stated_ancient_year_beats_the_word_and_a_modern_one_does_not(self) -> None:
        said = self.dated("an Iron Age hillfort built c. 400 BC", "iron age")
        assert "beats the period word" in said
        dug = self.dated("an Iron Age hillfort, dug in the 19th century", "iron age")
        assert dug.value == "-1500"

    def test_a_year_answer_is_the_year(self) -> None:
        assert check("period_start", "built in 449 BC", "-449").value == "-449"

    def test_a_round_without_the_rule_keeps_the_start_of_the_period(self) -> None:
        got = check("period_start", "an Iron Age hillfort", rule=R.RECHECK, period_rule="D111",
                    period_name="iron age")  # fmt: skip
        assert got.value == "-800"


class TestWhatAWordIsReadWith:
    """A coarse word takes the epoch of the monument type the answers leave, never of a stored type
    that is under question (D137)."""

    QUOTE = "This monument is prehistoric."

    def both(self, kind: str | None, quote: str = QUOTE, *, on: dict[str, Any] | None = None,
             fields: tuple[str, ...] = ("period_start", "site_type"), counted: Any = None) -> Any:  # fmt: skip
        quotes = [{"url": PAGE, "quote": quote}]
        blocks: dict[str, Any] = {
            "period_start": {"decision": "replace", "value": None, "period_name": "prehistoric",
                             "quotes": quotes, "reasoning": "r"},
            "site_type": {"decision": "replace", "value": kind, "reasoning": "r",
                          "quotes": [{"url": PAGE, "quote": f"a {kind}"}]},
        }  # fmt: skip
        if kind is None:
            blocks["site_type"].update(decision="unresolved", quotes=[])
        text = json.dumps({"fields": {field: blocks[field] for field in fields}})
        return A.check_shape(text, fields, on or line(), OPEN, R.D136, counted)["period_start"]

    def stored(self, kind: str | None, opened: bool = True) -> dict[str, Any]:
        return line(site_type=kind, open={"site_type": {}} if opened else {})

    def test_the_type_of_the_same_answer_counts(self) -> None:
        assert self.both("Stone circle").value == "-4500"
        assert self.both(None).value == "-4501"

    def test_the_type_under_question_does_not(self) -> None:
        fort = "The prehistoric hillfort of Foo."
        for kind in ("Stone circle", None):
            assert self.both("Fortress/citadel", fort, on=self.stored(kind)).value == "-1500"
        assert self.both(None, on=self.stored("Stone circle")).value == "-4501"

    def test_a_type_nobody_asked_about_does(self) -> None:
        alone = ("period_start",)
        settled = self.stored("Stone circle", opened=False)
        assert self.both(None, on=settled, fields=alone).value == "-4500"

    def test_the_type_an_earlier_round_counted_does(self) -> None:
        alone = ("period_start",)
        asked = self.stored("Fortress/citadel")
        assert self.both(None, on=asked, fields=alone).value == "-4501"
        counted = {"site_type": "Stone circle"}
        assert self.both(None, on=asked, fields=alone, counted=counted).value == "-4500"

    def test_the_country_of_the_same_answer_counts(self) -> None:
        def block(value: str | None, quote: str, **more: Any) -> dict[str, Any]:
            quotes = [{"url": PAGE, "quote": quote}]
            return {
                "decision": "replace",
                "value": value,
                "quotes": quotes,
                "reasoning": "r",
                **more,
            }

        neolithic = block(None, "a Neolithic site", period_name="neolithic")
        text = json.dumps(
            {"fields": {"period_start": neolithic, "country": block("Peru", "in Peru")}}
        )
        on = line()
        on["fields"]["country"]["evidence"]["spellings"].append("Syria")
        moved = json.dumps(
            {"fields": {"period_start": neolithic, "country": block("Syria", "in Syria")}}
        )
        asked = ("period_start", "country")
        here = check("period_start", "a Neolithic site", period_name="neolithic").value
        assert A.check_shape(text, asked, on, OPEN, R.D136)["period_start"].value == here
        assert A.check_shape(moved, asked, on, OPEN, R.D136)["period_start"].value == "-4501"


# ------------------------------------------------------------------------------ the source link
class TestTheNames:
    def url(self, quote: str, name: str, aliases: tuple[str, ...] = (), **kw: Any) -> Any:
        on = line(name=name, aliases=list(aliases))
        return check("source_url", quote, PAGE, on=on, **kw)

    def test_letters_that_do_not_decompose_are_folded(self) -> None:
        assert not isinstance(self.url("Kizkalesi is a castle", "Kızkalesi"), str)
        assert not isinstance(self.url("Biskupin, Zlota", "Złota"), str)
        assert "no quote names" in self.url("Kizkalesi is a castle", "Kızkalesi", rule=R.RECHECK,
                                            period_rule=None)  # fmt: skip

    def test_another_name_on_record_names_the_site(self) -> None:
        assert not isinstance(
            self.url("Hattuscha war die Hauptstadt", "Bogazkoy", ("Hattuscha",)), str
        )
        assert "no quote names" in self.url("Hattuscha war die Hauptstadt", "Bogazkoy")


# ------------------------------------------------------------------------------ the point
class TestTheGrids:
    @pytest.mark.parametrize(
        ("text", "near", "point"),
        [
            ("SE7060407233", (53.8, -1.0), (53.5564, -0.9355)),
            ("NGR: SP 78865 91693", (52.5, -0.8), (52.5176, -0.8388)),
            ("Grid reference SJ 569 091", (52.7, -2.6), (52.678, -2.639)),
            ("19L 192420 8504473", (-13.5, -71.8), (-13.509, -71.8412)),
            ("8 181 271 N, 763 804 E, 227 m", (-16.4, -72.5), (-16.4356, -72.5296)),
            ("E 590271, N 8561137", (-13.0, -74.2), (-13.0121, -74.1674)),
            ("Easting/Northing: 8522404, 4578685", (41.32, 45.27), (41.3420, 45.2664)),
            ("4578685 8522404", (41.32, 45.27), (41.3420, 45.2664)),
            ("R 4567890 H 5678901", (52.0, 13.0), (51.241, 12.971)),
            ("R 4567890 H 5678901", (51.2, 22.0), (51.236, 21.971)),
            ("L'inscription de Sidi Saïd 84 CL. 470,5-401,1.", (34.07, -5.57), (34.2088, -5.7186)),
        ],
    )
    def test_a_reference_is_read(self, text: str, near: tuple[float, float],
                                 point: tuple[float, float]) -> None:  # fmt: skip
        lat, lon, _step = G.nearest(text, near)
        assert (lat, lon) == pytest.approx(point, abs=0.003)

    def test_a_band_letter_s_is_north_or_south_by_the_point_it_is_checked_against(self) -> None:
        north = G.nearest("30S 447000 4100000", (37.0, -3.6))
        south = G.nearest("30S 447000 4100000", (-53.0, -3.6))
        assert north[0] == pytest.approx(37.04, abs=0.05) and south[0] < 0

    def test_two_references_or_none_are_refused(self) -> None:
        for text in (
            "SP 78865 91693 and SE7060407233",
            "no reference",
            "H 1499 4161",
            "33522404, 4578685",  # no zone 33
            "8922404, 4978685",  # no easting either way
            "CL. 470,5-401,1 et CL. 512,3-388,0",  # two sites of one page
            "470,5-401,1",  # nothing says which grid
        ):
            with pytest.raises(A.Rejected):
                G.nearest(text, (52.0, -1.0))

    def test_a_point_that_marks_the_village_gives_way_to_the_sites_own(self) -> None:
        # the stored point is 53.8, -1.0; 0.0045 degrees of latitude are 0.5 km
        assert check("coordinates", "53.8045, -1.0", "53.8045, -1.0").decision == "replace"
        near = check("coordinates", "53.8018, -1.0", "53.8018, -1.0")
        assert "within 0.3 km it is the stored point" in near
        other = check("coordinates", "53.8045, -1.0", "53.8045, -1.0", rule=R.RECHECK)
        assert "within 1.0 km it is the stored point" in str(other)

    def test_a_coordinates_answer_may_quote_one(self) -> None:
        got = check("coordinates", "SE7060407233", "53.5564, -0.9355")
        assert not isinstance(got, str)
        assert "from the value" in check("coordinates", "SE7060407233", "53.9, -0.9355")
        assert "grid reference" in check("coordinates", "SE7060407233", "53.5564, -0.9355",
                                         rule=R.RECHECK, period_rule=None)  # fmt: skip

    def test_a_square_of_ten_kilometres_places_no_site(self) -> None:
        assert "holds no point" in check("coordinates", "SE 7 0", "53.5564, -0.9355")

    @pytest.mark.parametrize("host", ["www.openstreetmap.org", "www.geonames.org", "mapcarta.com"])
    def test_openstreetmap_and_geonames_are_no_source_of_a_point(self, host: str) -> None:
        said = check("coordinates", "53.5564, -0.9355", "53.5564, -0.9355", url=f"https://{host}/1")
        assert "no source of a point" in said

    def test_the_command_prints_the_point_in_decimals(self, capsys: Any) -> None:
        assert G.main(["--near", "-13.0, -74.2", "E 590271, N 8561137"]) == 0
        assert capsys.readouterr().out.startswith("-13.01")
        assert G.main(["--near", "-13.0, -74.2", "nothing"]) == 1


# ------------------------------------------------------------------------------ the country
class TestTheCountry:
    def test_a_spelling_of_the_database_named_by_the_quote(self) -> None:
        got = check("country", "a site in southern Turkey", "Türkiye")
        assert not isinstance(got, str)

    def test_every_refusal(self) -> None:
        assert "not one of the spellings" in check("country", "in Turkey", "Turkey")
        assert "no quote names" in check("country", "in Anatolia", "Türkiye")
        assert "that is keep" in check("country", "in England", "England")
        assert "is not the stored" in check("country", "in Wales", "Wales", "keep")
        # a part of the United Kingdom is named itself, not by the kingdom
        assert "no quote names" in check("country", "in the United Kingdom", "Wales")
