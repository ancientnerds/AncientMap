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
        ],
    )
    def test_a_synonym_or_a_foreign_word_names_the_type(self, quote: str, site_type: str) -> None:
        assert not isinstance(check("site_type", quote, site_type), str)

    def test_a_word_of_another_type_does_not(self) -> None:
        said = check("site_type", "the ancient agora", "Temple")
        assert "no quote holds a word of 'Temple'" in said

    def test_a_word_inside_a_longer_one_does_not(self) -> None:
        assert not TY.names_type("the campaign of 1923", "Fortress/citadel")  # not "camp"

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

    def test_a_coarse_word_goes_to_the_oldest_band(self) -> None:
        assert self.dated("a prehistoric settlement", "prehistoric").value == "-4501"

    def test_a_coarse_word_beside_a_monument_type_takes_the_types_epoch(self) -> None:
        stone = self.dated("a prehistoric stone circle", "prehistoric")
        assert int(stone.value) == PW.band_year("neolithic", line(), ["x"])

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
        for text in ("SP 78865 91693 and SE7060407233", "no reference", "H 1499 4161"):
            with pytest.raises(A.Rejected):
                G.nearest(text, (52.0, -1.0))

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
