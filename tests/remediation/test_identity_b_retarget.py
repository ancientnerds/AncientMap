"""D13: the re-target question, its exact answer shape, the machine gates and the re-check.

DB-less and offline (`identity_b_fixtures`): every cited page is stored beforehand, every article
resolution is a dict. The case is Chania, the Cretan town whose record describes the town while the
ancient site is Kydonia.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation", REPO / "output" / "remediation" / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from identity import common  # noqa: E402
from identity import retarget as RT  # noqa: E402
from identity import rounds as R  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from tests.remediation.identity_b_fixtures import (  # noqa: E402
    ENT,
    NOW,
    WP,
    entity,
    html,
    resolution,
    store,
)
from tests.remediation.identity_fixtures import export_of, ext, site  # noqa: E402

CHANIA = "c4a1a000-0000-4000-8000-000000000001"
OTHER = "c4a1a000-0000-4000-8000-000000000002"
KYDONIA_TEXT = "Kydonia was an ancient city on the north coast of Crete."
COORD_TEXT = "Its centre lies at 35.519 N, 24.015 E."


def q(url: str, text: str) -> dict[str, str]:
    return {"url": url, "quote": text}


def context(**over: Any) -> dict[str, Any]:
    ctx = context_of()
    ctx.update(over)
    return ctx


def context_of(**columns: Any) -> dict[str, Any]:
    """The context of an exported row with these columns."""
    row = site(
        **{
            "id": CHANIA,
            "name": "Chania",
            "country": "Greece",
            "site_type": "City/town/settlement",
            "lat": 35.5135,
            "lon": 24.0180,
            "source_url": WP + "Chania",
            "description": "Chania is a city on the island of Crete, Greece.",
            "description_chars": 48,
            **columns,
        }
    )
    funnel = {
        "tier": "A+rx",
        "p31": ["city"],
        "p31_modern": ["city"],
        "sentence1": "Chania is a city on the island of Crete, Greece.",
        "opening_match": "city",
        "shared_with": [],
    }
    cache = [{"lang": "en", "title": "Chania", "path": "C:/cache/en/abc.json"}]
    candidates = [{"id": OTHER, "name": "Kydonia", "why": "70 m away", "metres": 70.0}]
    return RT.site_context(
        row,
        funnel,
        {"wikidata_qid": ["Q100"], "enwiki_title": ["Chania"]},
        candidates,
        cache,
        "2026-10-08 20:35:11+00",
    )


def target(**over: Any) -> dict[str, Any]:
    base = {
        "name": {"value": "Kydonia", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]},
        "qid": {"value": "Q200", "quotes": [q(ENT.format("Q200"), "Kydonia")]},
        "enwiki_title": {"value": "Kydonia", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]},
        "source_url": {"value": WP + "Kydonia", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]},
        "coordinates": {"lat": 35.519, "lon": 24.015, "quotes": [q(WP + "Kydonia", COORD_TEXT)]},
    }
    base.update(over)
    return base


def answer(verdict: str = "RETARGET", **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "site_id": CHANIA,
        "verdict": verdict,
        "why": "The record describes the town; the ancient site is Kydonia.",
        "quotes": [q(WP + "Chania", "Chania is a city on the island of Crete")],
        "target": target() if verdict == "RETARGET" else None,
        "merge_with": None,
        "modern_text": None,
    }
    base.update(over)
    return base


def parse(data: dict[str, Any], ctx: dict[str, Any] | None = None) -> RT.Answer:
    return RT.parse_web(json.dumps(data), ctx or context())


# ------------------------------------------------------------------------------ the context
class TestTheContext:
    def test_the_context_carries_everything_the_question_is_a_function_of(self) -> None:
        ctx = context()
        assert ctx["qids"] == ["Q100"] and ctx["enwiki"] == ["Chania"]
        assert ctx["why"]["tier"] == "A+rx" and ctx["scope_status"] is None
        assert ctx["merge_candidates"][0]["id"] == OTHER
        json.dumps(ctx)  # JSON-able: it is stored with the round

    def test_merge_candidates_are_the_sharers_and_the_pairs_nearest_first(self) -> None:
        shared = [{"id": "s1", "name": "Shared"}]
        pairs = [
            {"a": "x", "b": "p1", "metres": 250.0, "similarity": 0.6},
            {"a": "p2", "b": "x", "metres": 40.0, "similarity": 0.9},
            {"a": "y", "b": "z", "metres": 1.0, "similarity": 1.0},
            {"a": "x", "b": "s1", "metres": 100.0, "similarity": 0.8},
        ]
        got = RT.merge_candidates("x", shared, pairs, {"p1": "One", "p2": "Two", "s1": "Shared"})
        assert [c["id"] for c in got] == ["p2", "s1", "p1"]
        assert "carries the same Wikidata item" in got[1]["why"] and "100 m away" in got[1]["why"]
        only_shared = RT.merge_candidates("x", shared, [], {})
        assert only_shared[0]["metres"] is None

    def test_the_nearest_shown_records_are_candidates_whatever_their_name(self) -> None:
        """Hisarya and Diocletianopolis lie 30 m apart, Ravenglass and Glannoventa 700 m."""
        here = {"id": "x", "lat": 42.5, "lon": 24.7}
        shown = [here, {"id": "far", "lat": 42.53, "lon": 24.7}, {"id": "east", "lat": 42.5, "lon": 24.75},
                 *({"id": f"n{i:02d}", "lat": 42.5 + i / 1000, "lon": 24.7} for i in range(1, 15))]  # fmt: skip
        near = RT.neighbours(here, shown)
        assert [other for _, other in near] == [f"n{i:02d}" for i in range(1, RT.NEIGHBOURS + 1)]
        assert near[0][0] == pytest.approx(111, abs=1)
        assert RT.neighbours(here, shown[:3]) == []  # 3.3 and 4.1 km
        pairs = [{"a": "x", "b": "n01", "metres": 111.0, "similarity": 0.6}]
        got = RT.merge_candidates("x", [], pairs, {"n01": "One", "n02": "Two"}, near[:2])
        assert [(c["name"], c["why"]) for c in got] == [
            ("One", "111 m away with a similar name (trigram 0.6)"), ("Two", "222 m away")]  # fmt: skip

    def test_the_cache_index_gives_absolute_paths_per_site(self, tmp_path: Path) -> None:
        (tmp_path / "INDEX.jsonl").write_text(
            json.dumps({"site_id": "s", "lang": "en", "title": "T", "file": "en\\abc.json"}) + "\n",
            encoding="utf-8",
        )
        got = RT.cache_entries(tmp_path)
        assert got["s"][0]["path"] == (tmp_path / "en" / "abc.json").as_posix()
        with pytest.raises(common.IdentityError, match="not built"):
            RT.cache_entries(tmp_path / "nowhere")

    def test_the_pilot_is_spread_over_the_funnel_order(self) -> None:
        qs = [R.Question(f"s{i:02d}", {}) for i in range(20)]
        assert RT.pilot_sites(qs, 4) == ["s00", "s05", "s10", "s15"]
        with pytest.raises(common.IdentityError):
            RT.pilot_sites(qs, 0)
        with pytest.raises(common.IdentityError):
            RT.pilot_sites(qs, 21)

    def test_holders_are_who_carries_each_item(self) -> None:
        a, b = site(), site(scope_status="retired")
        exported = export_of(
            [a, b],
            ext_ids=[ext(a["id"], "wikidata_qid", "Q9"), ext(b["id"], "wikidata_qid", "Q9"),
                     ext(a["id"], "enwiki_title", "T")],
        )  # fmt: skip
        held = RT.holders_of(exported)
        assert sorted(h["site_id"] for h in held["Q9"]) == sorted([a["id"], b["id"]])
        assert "T" not in held


class TestTheQuestion:
    def test_the_prompt_states_the_record_the_rules_and_the_answer_shape(self) -> None:
        text = RT.render_web(context())
        assert "id:           " + CHANIA in text and "35.5135, 24.018" in text
        assert "Wikidata:     Q100 (https://www.wikidata.org/wiki/Q100)" in text
        assert f"Chania ({WP}Chania)" in text
        assert "funnel tier A+rx" in text and "reads as a city" in text
        assert "RECORDS A MERGE MAY NAME" in text and f"Kydonia ({OTHER})" in text
        assert 'en.wikipedia "Chania": C:/cache/en/abc.json' in text
        assert "within 25 km of the stored point" in text
        assert '"verdict": "KEEP | RETARGET | RETIRE | MERGE | UNDECIDED"' in text
        assert "own item: Q..." in text and "Keep the record's own name" in text
        assert "EARLIER ANSWER" not in text

    def test_a_re_ask_shows_why_the_earlier_answer_was_held(self) -> None:
        text = RT.render_web(context(), "target.qid: Q200 is not proven at the coordinates given")
        assert "AN EARLIER ANSWER TO THIS QUESTION WAS NOT COUNTED" in text
        assert "target.qid: Q200 is not proven" in text

    def test_a_record_without_candidates_or_cache_has_neither_section(self) -> None:
        text = RT.render_web(context(merge_candidates=[], cache=[], qids=[], enwiki=[]))
        assert "RECORDS A MERGE MAY NAME" not in text and "CACHED WIKIPEDIA" not in text
        assert "Wikidata:     none" in text and "Wikipedia:    none" in text

    def test_the_prompt_is_a_pure_function_of_the_context(self) -> None:
        assert RT.render_web(context()) == RT.render_web(copy.deepcopy(context()))


# ------------------------------------------------------------------------------ the answer shape
class TestTheAnswerShape:
    def test_a_complete_retarget_parses(self) -> None:
        got = parse(answer())
        assert got.verdict == "RETARGET" and got.target is not None
        assert (got.target.qid.value, got.target.enwiki_title.value) == ("Q200", "Kydonia")
        assert (got.target.lat, got.target.lon) == (35.519, 24.015)

    def test_keep_retire_and_merge_parse_with_their_own_fields(self) -> None:
        assert parse(answer("KEEP")).verdict == "KEEP"
        assert parse(answer("RETIRE")).target is None
        assert parse(answer("MERGE", merge_with=OTHER)).merge_with == OTHER

    @pytest.mark.parametrize(
        ("over", "match"),
        [
            ({"site_id": OTHER}, "is not this question's"),
            ({"verdict": "MAYBE"}, "is not one of KEEP, RETARGET, RETIRE, MERGE"),
            ({"quotes": []}, "needs at least 1 quote"),
            ({"why": "  "}, "trimmed, non-empty"),
            ({"merge_with": OTHER}, "merge_with is null unless"),
            ({"target": None}, "carries"),
        ],
    )
    def test_the_envelope_rules(self, over: dict[str, Any], match: str) -> None:
        with pytest.raises(R.AnswerError, match=match):
            parse(answer(**over))

    def test_a_missing_or_extra_key_is_refused(self) -> None:
        data = answer()
        del data["why"]
        with pytest.raises(R.AnswerError, match="carries"):
            parse(data)
        with pytest.raises(R.AnswerError, match="not JSON"):
            RT.parse_web("{nope", context())

    @pytest.mark.parametrize("verdict", ["KEEP", "RETIRE", "MERGE"])
    def test_only_a_retarget_carries_a_target(self, verdict: str) -> None:
        data = answer(verdict, target=target(), merge_with=OTHER if verdict == "MERGE" else None)
        with pytest.raises(R.AnswerError, match="target is null unless the verdict is RETARGET"):
            parse(data)

    def test_a_merge_names_one_of_the_candidates(self) -> None:
        with pytest.raises(R.AnswerError, match="none of the candidates"):
            parse(answer("MERGE", merge_with="00000000-0000-4000-8000-00000000dead"))
        with pytest.raises(R.AnswerError, match="none of the candidates"):
            parse(answer("MERGE", merge_with=None))

    @pytest.mark.parametrize(
        ("key", "value", "match"),
        [
            ("qid", {"value": "Q100", "quotes": [q(ENT.format("Q100"), "Chania")]}, "own item"),
            ("qid", {"value": "kydonia", "quotes": [q(ENT.format("Q200"), "K")]}, "not an item id"),
            (
                "qid",
                {"value": "Q200", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]},
                "a quote cites",
            ),
            (
                "enwiki_title",
                {"value": "Chania", "quotes": [q(WP + "Chania", "Chania is a city")]},
                "own article",
            ),
            (
                "enwiki_title",
                {"value": "Kydonia#History", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]},
                "not an article title",
            ),
            (
                "enwiki_title",
                {"value": "Kydonia", "quotes": [q(WP + "Cydonia", KYDONIA_TEXT)]},
                "a quote cites https://en.wikipedia.org/wiki/Kydonia",
            ),
            (
                "name",
                {"value": "Cydonia", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]},
                "holds the name word for word",
            ),
            (
                "source_url",
                {"value": WP + "Chania", "quotes": [q(WP + "Chania", "Chania")]},
                "current source_url",
            ),
            (
                "source_url",
                {"value": WP + "Cydonia", "quotes": [q(WP + "Cydonia", "Cydonia")]},
                "names the article given as enwiki_title",
            ),
            (
                "source_url",
                {
                    "value": "https://ancientnerds.com/x",
                    "quotes": [q("https://ancientnerds.com/x", "x")],
                },
                "never fetched here",
            ),
            (
                "source_url",
                {
                    "value": "https://example.org/kydonia",
                    "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)],
                },
                "a quote cites the page given",
            ),
        ],
    )
    def test_every_cell_rule_an_answer_can_break_on_its_own(
        self, key: str, value: dict[str, Any], match: str
    ) -> None:
        data = answer()
        data["target"][key] = value
        with pytest.raises(R.AnswerError, match=match):
            parse(data)

    @pytest.mark.parametrize(
        "coordinates",
        [
            {"lat": 91, "lon": 24.0, "quotes": [q(WP + "Kydonia", COORD_TEXT)]},
            {"lat": 35.5, "lon": "24", "quotes": [q(WP + "Kydonia", COORD_TEXT)]},
            {"lat": True, "lon": 24.0, "quotes": [q(WP + "Kydonia", COORD_TEXT)]},
            {"lat": 35.5, "lon": 24.0, "quotes": []},
        ],
    )
    def test_the_coordinates_are_numbers_with_a_quote(self, coordinates: dict[str, Any]) -> None:
        data = answer()
        data["target"]["coordinates"] = coordinates
        with pytest.raises(R.AnswerError):
            parse(data)

    def test_a_non_wikipedia_source_url_is_allowed_when_it_quotes_its_own_page(self) -> None:
        data = answer()
        page = "https://example.org/kydonia"
        data["target"]["source_url"] = {"value": page, "quotes": [q(page, "Kydonia")]}
        assert parse(data).target.source_url.value == page  # type: ignore[union-attr]

    def test_the_cited_urls_and_the_titles_to_resolve(self) -> None:
        got = parse(answer())
        assert RT.cited_web(got, {}) == {WP + "Chania", WP + "Kydonia", ENT.format("Q200")}
        assert RT.titles_web(got, {}) == {"Kydonia"}
        assert RT.titles_web(parse(answer("KEEP")), {}) == set()


# ------------------------------------------------------------------------------ the decision
@pytest.fixture
def library(tmp_path: Path) -> Q.Library:
    pages = tmp_path / "pages"
    store(
        pages,
        ENT.format("Q200"),
        entity("Q200", "Kydonia", 35.5190, 24.0150, {"en": ["Cydonia"]}, "ancient city in Crete"),
        content_type="application/json",
    )
    store(pages, WP + "Kydonia", html(KYDONIA_TEXT, COORD_TEXT))
    store(pages, WP + "Chania", html("Chania is a city on the island of Crete, Greece."))
    return Q.Library(REPO, pages)


TITLES = {"Kydonia": resolution("Q200", 35.519, 24.015, canonical_title="Kydonia")}


def decide(
    data: dict[str, Any],
    library: Q.Library,
    *,
    titles: dict[str, Any] | None = None,
    holders: dict[str, Any] | None = None,
    ctx: dict[str, Any] | None = None,
) -> R.Outcome:
    c = ctx or context()
    return RT.decide_web(
        parse(data, c), c, R.Env(library, TITLES if titles is None else titles), holders or {}
    )


class TestTheMachineGates:
    def test_a_sourced_target_at_the_site_s_place_is_decided_with_its_facts(
        self, library: Q.Library
    ) -> None:
        got = decide(answer(), library)
        assert got.status == R.DECIDED, got.reason
        cells = got.data["target"]
        assert cells["qid"]["note"].startswith("Q200 ('Kydonia'): P625 ")
        assert "resolved as the refresh resolves it" in cells["enwiki_title"]["note"]
        assert cells["name"]["note"] == "'Kydonia' is a name of Q200"
        assert cells["coordinates"]["note"].endswith("m from the stored point")
        assert got.data["facts"]["label"] == "Kydonia"
        assert got.data["facts"]["description"] == "ancient city in Crete"
        assert 0 < got.data["facts"]["moved_m"] < 2000
        assert all(q["outcome"] == "found" for q in cells["name"]["quotes"])

    def test_keep_retire_and_merge_are_decided_on_their_quotes_alone(
        self, library: Q.Library
    ) -> None:
        for verdict in ("KEEP", "RETIRE"):
            assert decide(answer(verdict), library).status == R.DECIDED
        merged = decide(answer("MERGE", merge_with=OTHER), library)
        assert merged.status == R.DECIDED and merged.data["merge_with"] == OTHER

    def test_a_quote_the_page_does_not_hold_holds_the_site(self, library: Q.Library) -> None:
        data = answer()
        data["target"]["name"]["quotes"] = [q(WP + "Kydonia", "Kydonia was founded by aliens")]
        got = decide(data, library)
        assert got.status == R.HELD and got.reason.startswith("target.name: a quote does not count")
        bad = answer("KEEP", quotes=[q(WP + "Chania", "Chania is a village in Wales")])
        assert decide(bad, library).reason.startswith("quotes: a quote does not count")

    @pytest.mark.parametrize(
        ("titles", "match"),
        [
            ({"Kydonia": resolution("Q200", 35.5, 24.0, canonical_title=None)}, "no English Wikipedia page"),
            ({"Kydonia": resolution("Q200", 35.5, 24.0, canonical_title="Kydonia", disambiguation=True)}, "disambiguation"),
            ({"Kydonia": resolution("Q200", 35.5, 24.0, canonical_title="Kydonia", redirected=True)}, "redirects"),
            ({"Kydonia": resolution("Q999", 35.5, 24.0, canonical_title="Kydonia")}, "the daily refresh would write another pair"),
        ],
    )  # fmt: skip
    def test_the_article_gates_are_l5_s(
        self, library: Q.Library, titles: dict[str, Any], match: str
    ) -> None:
        got = decide(answer(), library, titles=titles)
        assert got.status == R.HELD and match in got.reason

    def test_an_item_not_at_the_coordinates_given_holds_the_site(self, library: Q.Library) -> None:
        data = answer()
        data["target"]["coordinates"]["lat"] = 35.55  # ~3.5 km from the item and the article
        got = decide(data, library)
        assert got.status == R.HELD and "is not proven at the coordinates given" in got.reason
        assert "P625" in got.reason and "the article" in got.reason

    def test_the_article_s_coordinates_prove_an_item_without_a_point(self, tmp_path: Path) -> None:
        pages = tmp_path / "pages"
        store(
            pages,
            ENT.format("Q200"),
            entity("Q200", "Kydonia", None, None),
            content_type="application/json",
        )
        store(pages, WP + "Kydonia", html(KYDONIA_TEXT, COORD_TEXT))
        store(pages, WP + "Chania", html("Chania is a city on the island of Crete, Greece."))
        got = decide(answer(), Q.Library(REPO, pages))
        assert got.status == R.DECIDED
        assert got.data["target"]["qid"]["note"].startswith("Q200 ('Kydonia'): the article ")

    def test_a_name_that_is_no_attested_form_holds_the_site(self, library: Q.Library) -> None:
        data = answer()
        data["target"]["name"] = {
            "value": "Kydonia Ruins",
            "quotes": [
                q(WP + "Kydonia", "Kydonia was an ancient city on the north coast of Crete.")
            ],
        }
        data["target"]["name"]["quotes"][0]["quote"] = "Kydonia Ruins"
        store_pages = library.pages
        store(
            store_pages,
            WP + "Kydonia",
            html(KYDONIA_TEXT, COORD_TEXT, "Kydonia Ruins are visible."),
        )
        library2 = Q.Library(REPO, store_pages)
        got = decide(data, library2)
        assert got.status == R.HELD and "is no English label or alias of Q200" in got.reason

    def test_the_case_of_the_name_counts_like_the_rest_of_its_spelling(
        self, library: Q.Library
    ) -> None:
        # the written value is the model's own string: an all-caps or lower-case form that the
        # quote does not hold, or that nothing attests, is not the attested one
        shouted = target(name={"value": "KYDONIA", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]})
        with pytest.raises(R.AnswerError, match="holds the name word for word"):
            parse(answer(target=shouted))
        store(
            library.pages, WP + "Kydonia", html(KYDONIA_TEXT, COORD_TEXT, "kydonia, in lower case")
        )
        low = target(
            name={"value": "kydonia", "quotes": [q(WP + "Kydonia", "kydonia, in lower case")]}
        )
        got = decide(answer(target=low), Q.Library(REPO, library.pages))
        assert got.status == R.HELD and "is no English label or alias of Q200" in got.reason

    def test_an_alias_of_the_item_or_the_article_s_title_is_an_attested_name(
        self, library: Q.Library
    ) -> None:
        data = answer()
        data["target"]["name"] = {"value": "Cydonia", "quotes": [q(WP + "Kydonia", "Cydonia")]}
        store(
            library.pages, WP + "Kydonia", html(KYDONIA_TEXT, COORD_TEXT, "Cydonia is a variant.")
        )
        assert decide(data, Q.Library(REPO, library.pages)).status == R.DECIDED

    def test_a_target_far_from_the_stored_point_is_a_coordinate_question(
        self, library: Q.Library
    ) -> None:
        ctx = context(lat=36.5, lon=25.5)
        got = decide(answer(), library, ctx=ctx)
        assert got.status == R.HELD and "more than 25 km" in got.reason
        assert "a coordinate question, not a re-target" in got.reason

    def test_an_item_another_visible_record_carries_is_a_merge_not_a_retarget(
        self, library: Q.Library
    ) -> None:
        holders = {"Q200": [{"site_id": OTHER, "name": "Kydonia", "scope_status": None}]}
        got = decide(answer(), library, holders=holders)
        assert got.status == R.HELD and "that is a MERGE, not a re-target" in got.reason
        retired = {"Q200": [{"site_id": OTHER, "name": "Kydonia", "scope_status": "retired"}]}
        assert decide(answer(), library, holders=retired).status == R.DECIDED
        own = {"Q200": [{"site_id": CHANIA, "name": "Chania", "scope_status": None}]}
        assert decide(answer(), library, holders=own).status == R.DECIDED

    def test_an_entity_page_that_cannot_be_read_holds_the_site(self, tmp_path: Path) -> None:
        pages = tmp_path / "pages"
        store(pages, ENT.format("Q200"), b"", content_type="application/json", status=404)
        store(pages, WP + "Kydonia", html(KYDONIA_TEXT, COORD_TEXT))
        store(pages, WP + "Chania", html("Chania is a city on the island of Crete, Greece."))
        got = decide(answer(), Q.Library(REPO, pages))
        assert got.status == R.HELD and "fetch failed" in got.reason

    def test_a_redirect_entity_page_holds_the_site(self, tmp_path: Path) -> None:
        pages = tmp_path / "pages"
        store(
            pages,
            ENT.format("Q200"),
            entity("Q999", "Kydonia", 35.519, 24.015),
            content_type="application/json",
        )
        store(pages, WP + "Kydonia", html(KYDONIA_TEXT, COORD_TEXT))
        store(pages, WP + "Chania", html("Chania is a city on the island of Crete, Greece."))
        got = decide(answer(), Q.Library(REPO, pages))
        assert got.status == R.HELD and "a redirect" in got.reason


class TestTheSpec:
    @pytest.mark.usefixtures("registry_until_d153")
    def test_the_web_stage_is_the_web_verifier_s(self) -> None:
        spec = RT.web_spec({})
        assert (spec.stage, spec.role, spec.model) == (
            "retarget-web",
            "web_verifier",
            "claude-sonnet-5-5",
        )
        assert RT.recheck_spec().role == "adversarial"
        assert RT.recheck_spec().model == "claude-sonnet-5-5"

    def test_the_spec_decides_through_the_holders_it_was_built_with(
        self, library: Q.Library
    ) -> None:
        holders = {"Q200": [{"site_id": OTHER, "name": "K", "scope_status": None}]}
        spec = RT.web_spec(holders)
        c = context()
        got = spec.decide(parse(answer(), c), c, R.Env(library, TITLES))
        assert got.status == R.HELD


# ------------------------------------------------------------------------------ the re-check
def web_decision(library: Q.Library, data: dict[str, Any] | None = None) -> dict[str, Any]:
    out = decide(data or answer(), library)
    return {"site_id": CHANIA, "status": out.status, "reason": out.reason, "data": out.data}


class TestTheRecheck:
    def test_it_asks_every_decided_verdict_that_is_not_keep_with_its_proposal(
        self, library: Q.Library
    ) -> None:
        asked = [R.Question(CHANIA, context()), R.Question(OTHER, context(site_id=OTHER))]
        decisions = {CHANIA: web_decision(library)}
        got = RT.recheck_questions(asked, decisions)
        assert [q_.site_id for q_ in got] == [CHANIA]
        proposal = got[0].context["proposal"]
        assert proposal["verdict"] == "RETARGET" and proposal["target"]["qid"]["value"] == "Q200"
        keep = {CHANIA: web_decision(library, answer("KEEP"))}
        assert RT.recheck_questions(asked, keep) == []
        held = {CHANIA: {**web_decision(library), "status": R.HELD}}
        assert RT.recheck_questions(asked, held) == []

    def test_the_prompt_shows_the_proposal_and_asks_to_refute_it(self, library: Q.Library) -> None:
        ctx = RT.recheck_questions(
            [R.Question(CHANIA, context())], {CHANIA: web_decision(library)}
        )[0].context
        text = RT.render_recheck(ctx)
        assert "try to REFUTE" in text and "THE PROPOSAL (verdict RETARGET)" in text
        assert "target.qid: Q200" in text and "target.coordinates: 35.519, 24.015" in text
        assert "the item's own label and description: 'Kydonia', 'ancient city in Crete'" in text
        assert "Is the proposed target exactly the ancient site" in text
        retire = RT.recheck_questions(
            [R.Question(CHANIA, context())], {CHANIA: web_decision(library, answer("RETIRE"))}
        )[0].context
        assert "nothing ancient is designated" in RT.render_recheck(retire)
        merge = RT.recheck_questions(
            [R.Question(CHANIA, context())],
            {CHANIA: web_decision(library, answer("MERGE", merge_with=OTHER))},
        )[0].context
        assert f"merge_with: {OTHER}" in RT.render_recheck(merge)

    def test_the_answer_confirms_with_a_quote_or_rejects_with_a_reason(self) -> None:
        ctx = {"site_id": CHANIA}
        ok = {
            "site_id": CHANIA,
            "verdict": "CONFIRM",
            "why": "read it",
            "quotes": [q(WP + "Kydonia", "Kydonia")],
        }
        assert RT.parse_recheck(json.dumps(ok), ctx).verdict == "CONFIRM"
        no_quote = {**ok, "quotes": []}
        with pytest.raises(R.AnswerError, match="needs at least 1 quote"):
            RT.parse_recheck(json.dumps(no_quote), ctx)
        reject = {**no_quote, "verdict": "REJECT"}
        assert RT.parse_recheck(json.dumps(reject), ctx).verdict == "REJECT"
        with pytest.raises(R.AnswerError, match="not CONFIRM or REJECT"):
            RT.parse_recheck(json.dumps({**ok, "verdict": "KEEP"}), ctx)
        with pytest.raises(R.AnswerError, match="is not this question's"):
            RT.parse_recheck(json.dumps({**ok, "site_id": OTHER}), ctx)

    def test_a_confirmation_whose_quote_is_not_found_is_held(self, library: Q.Library) -> None:
        ctx = {"site_id": CHANIA, "proposal": {"verdict": "RETARGET"}}
        review = RT.Review(CHANIA, "CONFIRM", "w", (q(WP + "Kydonia", "Kydonia was in Peru"),))
        got = RT.decide_recheck(review, ctx, R.Env(library, {}))
        assert got.status == R.HELD and got.reason.startswith("quotes: a quote does not count")
        good = RT.Review(CHANIA, "CONFIRM", "w", (q(WP + "Kydonia", KYDONIA_TEXT),))
        decided = RT.decide_recheck(good, ctx, R.Env(library, {}))
        assert decided.status == R.DECIDED and decided.data["proposed"] == "RETARGET"


class TestTheFinalState:
    def test_a_site_is_final_only_when_both_stages_agree(self) -> None:
        def web(verdict: str, status: str = R.DECIDED) -> dict[str, Any]:
            return {"status": status, "data": {"verdict": verdict}}

        def second(verdict: str, status: str = R.DECIDED) -> dict[str, Any]:
            return {"status": status, "data": {"verdict": verdict}}

        webs = {
            "a": web("KEEP"),
            "b": web("RETARGET"),
            "c": web("RETARGET"),
            "d": web("RETIRE"),
            "e": web("MERGE", R.HELD),
            "f": web("RETARGET"),
        }
        rechecks = {"b": second("CONFIRM"), "c": second("REJECT"), "f": second("CONFIRM", R.HELD)}
        got = {r["site_id"]: (r["verdict"], r["state"]) for r in RT.final_state(webs, rechecks)}
        assert got == {
            "a": ("KEEP", "keep"),
            "b": ("RETARGET", "confirmed"),
            "c": ("RETARGET", "rejected"),
            "d": ("RETIRE", "waiting-for-recheck"),
            "e": (None, "held"),
            "f": ("RETARGET", "waiting-for-recheck"),
        }
        assert NOW  # the fixtures' clock is shared


class TestTheEdges:
    def test_the_questions_are_the_funnel_records_and_an_unknown_site_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        row = site(id=CHANIA, name="Chania")
        monkeypatch.setattr(RT.export, "load_export", lambda path: export_of([row]))
        monkeypatch.setattr(RT, "cache_entries", lambda cache: {})
        monkeypatch.setattr(RT, "wiki_cache_dir", lambda root=None: tmp_path)
        funnel = {"id": CHANIA, "tier": "A", "p31": ["city"], "p31_modern": ["city"], "sentence1": "Chania is a city.",
                  "opening_match": "city", "shared_with": []}  # fmt: skip
        (tmp_path / "IDENTITY_FUNNEL.jsonl").write_text(json.dumps(funnel) + "\n", encoding="utf-8")
        (got,) = RT.web_questions(tmp_path)
        assert (
            got.site_id == CHANIA
            and got.context["why"]["tier"] == "A"
            and got.context["cache"] == []
        )
        assert RT.web_questions(tmp_path, exclude=[CHANIA]) == []
        assert [q_.site_id for q_ in RT.web_questions(tmp_path, sites=[CHANIA])] == [CHANIA]
        with pytest.raises(common.IdentityError, match="1 site.s. are not in the funnel"):
            RT.web_questions(tmp_path, sites=["00000000-0000-4000-8000-00000000dead"])

    def test_a_name_longer_than_a_name_column_is_refused(self) -> None:
        long_name = "K" * 501
        data = answer()
        data["target"]["name"] = {"value": long_name, "quotes": [q(WP + "Kydonia", long_name)]}
        with pytest.raises(R.AnswerError, match="longer than 500 characters"):
            parse(data)

    def test_a_source_url_with_a_control_character_is_refused(self) -> None:
        url = "https://example.org/ab"
        data = answer()
        data["target"]["source_url"] = {"value": url, "quotes": [q(url, "Kydonia")]}
        with pytest.raises(R.AnswerError, match="carries a control character"):
            parse(data)

    @pytest.mark.parametrize("url", ["ftp://example.org/kydonia", "http://localhost/kydonia"])
    def test_a_source_url_that_is_no_public_page_is_refused_with_its_quote(self, url: str) -> None:
        data = answer()
        data["target"]["source_url"] = {"value": url, "quotes": [q(url, "Kydonia")]}
        with pytest.raises(R.AnswerError, match="URL of the page|never fetched here"):
            parse(data)

    @pytest.mark.parametrize("verdict", ["KEEP", "RETIRE"])
    def test_only_a_merge_names_a_record_to_merge_with(self, verdict: str) -> None:
        with pytest.raises(R.AnswerError, match="merge_with is null unless the verdict is MERGE"):
            parse(answer(verdict, merge_with=OTHER))


# ------------------------------------------------------------------------------ the first contract
class TestTheFirstQuestion:
    """The gold run of 2026-10 asked under the first contract: its stored contexts carry none and
    must render and parse as they did."""

    def first(self) -> dict[str, Any]:
        ctx = context()
        del ctx["contract"], ctx["lead"]
        return ctx

    def test_a_context_without_a_contract_keeps_the_first_question(self) -> None:
        text = RT.render_web(self.first())
        assert "modern_text" not in text and "D83" not in text
        assert "modern_text" in RT.render_web(context())

    def test_its_answer_has_no_modern_text_and_no_empty_cells(self) -> None:
        data = answer()
        with pytest.raises(R.AnswerError, match="carries"):
            parse(data, self.first())
        del data["modern_text"]
        assert parse(data, self.first()).modern_text is None
        with pytest.raises(R.AnswerError, match="carries"):
            parse(data)
        data["target"]["qid"] = None
        with pytest.raises(R.AnswerError):
            parse(data, self.first())

    def test_an_unknown_contract_is_refused(self) -> None:
        with pytest.raises(common.IdentityError, match="unknown contract"):
            RT.render_web(context(contract="d13-v9"))


# ------------------------------------------------------------------------------ the review's lead
def finding(**over: Any) -> dict[str, Any]:
    """A line of `site_review/run.py findings --aspect identity --out FILE`."""
    entry = {"status": "wrong", "part": "article", "detail": "The article is the town.",
             "quote": "Chania is a city"}  # fmt: skip
    base = {"site_id": CHANIA, "name": "Chania", "round": 1, "at": "t", "aspect": "identity",
            "status": "wrong", "coherent": None, "detail": entry["detail"], "findings": [entry]}  # fmt: skip
    return {**base, **over}


class TestTheLead:
    def leads(self, tmp_path: Path, *rows: dict[str, Any]) -> dict[str, dict[str, Any]]:
        path = tmp_path / "leads.jsonl"
        common.write_jsonl(path, rows)
        return RT.load_leads(path)

    def test_the_finding_is_shown_as_a_lead_never_as_evidence(self, tmp_path: Path) -> None:
        lead = self.leads(tmp_path, finding())[CHANIA]
        text = RT.render_web(context(lead=lead))
        assert "a lead, never evidence" in text
        assert "its identity is wrong (article): The article is the town." in text
        assert 'it quotes: "Chania is a city"' in text
        assert "OFFLINE REVIEW" not in RT.render_web(context())

    def test_a_finding_without_a_quote_is_a_lead_too(self, tmp_path: Path) -> None:
        entry = {"status": "unclear", "part": "item", "detail": "The item is a town."}
        lead = self.leads(tmp_path, finding(status="unclear", findings=[entry]))[CHANIA]
        assert "it quotes" not in RT.render_web(context(lead=lead))

    @pytest.mark.parametrize(
        "rows", [(finding(aspect="name"),), (finding(status="missing"),), (finding(), finding())]
    )
    def test_another_finding_or_a_second_one_is_refused(
        self, tmp_path: Path, rows: tuple[dict[str, Any], ...]
    ) -> None:
        with pytest.raises(common.IdentityError, match="no identity finding|listed twice"):
            self.leads(tmp_path, *rows)

    def test_the_question_carries_it_and_a_lead_outside_the_funnel_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            RT.export, "load_export", lambda path: export_of([site(id=CHANIA, name="Chania")])
        )
        monkeypatch.setattr(RT, "cache_entries", lambda cache: {})
        monkeypatch.setattr(RT, "wiki_cache_dir", lambda root=None: tmp_path)
        funnel = {"id": CHANIA, "tier": "listed", "p31": [], "p31_modern": [], "sentence1": "",
                  "opening_match": None, "shared_with": []}  # fmt: skip
        common.write_jsonl(tmp_path / "IDENTITY_FUNNEL.jsonl", [funnel])
        leads = self.leads(tmp_path, finding())
        (got,) = RT.web_questions(tmp_path, leads=leads)
        assert got.context["lead"]["part"] == "article"
        assert "listed by name: no signal of the funnel fires on it" in RT.render_web(got.context)
        with pytest.raises(common.IdentityError, match="outside the funnel"):
            RT.web_questions(tmp_path, leads={OTHER: leads[CHANIA]})


# ------------------------------------------------------------------------------ D83
PAPER = "https://journals.example.edu/bayston"
PAPER_NAME = "The Kydonia mound was dug in 1935."
PAPER_POINT = "35.5190 N, 24.0150 E"


def d83(**over: Any) -> dict[str, Any]:
    """A target that has neither an item nor an article: the scholarly page proves name and point."""
    return target(
        **{
            "name": {"value": "Kydonia", "quotes": [q(PAPER, PAPER_NAME)]},
            "qid": None,
            "enwiki_title": None,
            "source_url": {"value": PAPER, "quotes": [q(PAPER, PAPER_NAME)]},
            "coordinates": {"lat": 35.519, "lon": 24.015, "quotes": [q(PAPER, PAPER_POINT)]},
            **over,
        }
    )


@pytest.fixture
def paper(library: Q.Library) -> Q.Library:
    store(library.pages, PAPER, html(PAPER_NAME, f"The mound lies at {PAPER_POINT}."))
    return Q.Library(REPO, library.pages)


class TestATargetWithoutAnItem:
    def test_a_scholarly_page_proves_the_name_and_the_point(self, paper: Q.Library) -> None:
        data = answer(target=d83())
        assert RT.titles_web(parse(data), {}) == set()
        got = decide(data, paper, titles={})
        assert got.status == R.DECIDED, got.reason
        cells = got.data["target"]
        assert cells["qid"] == {
            "value": None,
            "quotes": [],
            "note": "no Wikidata item of its own (D83)",
        }
        assert cells["enwiki_title"]["value"] is None
        assert cells["name"]["note"] == f"'Kydonia' is the name {PAPER} gives"
        assert cells["source_url"]["value"] == PAPER
        assert got.data["facts"]["label"] is None and got.data["facts"]["moved_m"] > 0

    def test_its_quotes_are_found_in_the_page_like_any_other(self, paper: Q.Library) -> None:
        bad = {"value": PAPER, "quotes": [q(PAPER, "Kydonia is on the moon")]}
        got = decide(answer(target=d83(source_url=bad)), paper, titles={})
        assert got.status == R.HELD and got.reason.startswith("target.source_url: a quote does not")

    def test_the_point_is_still_within_the_distance_gate(self, paper: Q.Library) -> None:
        got = decide(answer(target=d83()), paper, titles={}, ctx=context(lat=36.5, lon=25.5))
        assert got.status == R.HELD and "a coordinate question" in got.reason

    @pytest.mark.parametrize(
        "page",
        [
            WP + "Chania_Prefecture",
            "https://el.wikipedia.org/wiki/Kydonia",
            "https://www.wikidata.org/wiki/Q5",
            "https://commons.wikimedia.org/wiki/Category:Kydonia",
            "https://www.openstreetmap.org/node/1",
            "https://mapcarta.com/1234",
            "https://wikimapia.org/1234",
        ],
    )
    def test_a_wiki_or_a_map_database_is_no_scholarly_page(self, page: str) -> None:
        url = {"value": page, "quotes": [q(page, PAPER_NAME)]}
        named = {"value": "Kydonia", "quotes": [q(page, PAPER_NAME)]}
        with pytest.raises(R.AnswerError, match="target.source_url"):
            parse(answer(target=d83(source_url=url, name=named)))

    def test_the_name_comes_from_that_page(self) -> None:
        other = "https://journals.example.edu/another"
        named = {"value": "Kydonia", "quotes": [q(other, PAPER_NAME)]}
        with pytest.raises(R.AnswerError, match="comes from the source_url page"):
            parse(answer(target=d83(name=named)))

    @pytest.mark.parametrize(
        ("lat", "quote", "match"),
        [
            (35.519, "The mound lies above the bay.", "the quote states the point"),
            (35.60, PAPER_POINT, "m from the values given"),
        ],
    )
    def test_the_quote_states_the_point_given(self, lat: float, quote: str, match: str) -> None:
        place = {"lat": lat, "lon": 24.015, "quotes": [q(PAPER, quote)]}
        with pytest.raises(R.AnswerError, match=match):
            parse(answer(target=d83(coordinates=place)))

    def test_an_article_always_has_its_item(self) -> None:
        with pytest.raises(R.AnswerError, match="article has an item"):
            parse(answer(target=target(qid=None)))

    def test_an_item_without_an_article_is_proven_by_its_own_point(self, paper: Q.Library) -> None:
        mixed = d83(qid=target()["qid"])
        got = decide(answer(target=mixed), paper, titles={})
        assert got.status == R.DECIDED, got.reason
        assert got.data["target"]["enwiki_title"]["note"] == "no English article of its own (D83)"
        assert got.data["target"]["name"]["note"] == "'Kydonia' is a name of Q200"
        far = d83(
            qid=target()["qid"],
            coordinates={"lat": 35.55, "lon": 24.015, "quotes": [q(PAPER, PAPER_POINT)]},
        )
        assert (
            "is not proven at the coordinates given"
            in decide(answer(target=far), paper, titles={}).reason
        )

    def test_an_item_without_an_article_or_a_point_holds_the_site(self, paper: Q.Library) -> None:
        store(paper.pages, ENT.format("Q200"), entity("Q200", "Kydonia", None, None),
              content_type="application/json")  # fmt: skip
        got = decide(
            answer(target=d83(qid=target()["qid"])), Q.Library(REPO, paper.pages), titles={}
        )
        assert got.status == R.HELD and "is not proven at the coordinates given" in got.reason

    def test_an_item_whose_own_entry_names_an_english_article_is_held(
        self, paper: Q.Library
    ) -> None:
        def got(*badges: str) -> R.Outcome:
            link = {"site": "enwiki", "title": "Kydonia", "badges": list(badges)}
            store(paper.pages, ENT.format("Q200"),
                  entity("Q200", "Kydonia", 35.519, 24.015, enwiki=link),
                  content_type="application/json")  # fmt: skip
            data = answer(target=d83(qid=target()["qid"]))
            return decide(data, Q.Library(REPO, paper.pages), titles={})

        article = got("Q17437796")  # a featured article
        assert article.status == R.HELD
        assert "names the English article 'Kydonia'" in article.reason
        redirect = got("Q70893996")
        assert redirect.status == R.DECIDED, redirect.reason
        assert "links 'Kydonia', a redirect" in redirect.data["target"]["enwiki_title"]["note"]

    @pytest.mark.parametrize("item", [True, False])
    def test_a_name_in_another_script_is_no_public_name(self, item: bool) -> None:
        arabic = "كيدونيا"
        page = ENT.format("Q200") if item else PAPER
        over = {"qid": target()["qid"]} if item else {}
        named = {"value": arabic, "quotes": [q(page, arabic)]}
        with pytest.raises(R.AnswerError, match="target.name: .* Latin letters"):
            parse(answer(target=d83(name=named, **over)))
        for plain in ("Höyük", "ʿAin Ghazal 2"):
            named = {"value": plain, "quotes": [q(PAPER, plain)]}
            assert parse(answer(target=d83(name=named))).target.name.value == plain

    def test_an_item_without_an_article_takes_the_name_of_the_scholarly_page(
        self, paper: Q.Library
    ) -> None:
        """A label in another script, or a register's descriptor: both readers of 28 records agreed on
        the place, and the second one refused the descriptor as a name (2026-12-23)."""
        arabic = "كيدونيا"
        descriptor = "Round barrow on Hasting Hill, 230m west of Hasting Hill Farm"

        def got(labels: dict[str, str], **over: Any) -> R.Outcome:
            store(paper.pages, ENT.format("Q200"),
                  entity("Q200", "", 35.519, 24.015, labels=labels),
                  content_type="application/json")  # fmt: skip
            shown = {
                "value": "Q200",
                "quotes": [q(ENT.format("Q200"), next(iter(labels.values())))],
            }
            data = answer(target=d83(qid=shown, **over))
            return decide(data, Q.Library(REPO, paper.pages), titles={})

        for labels in ({"ar": arabic}, {"en": descriptor}):
            good = got(labels)
            assert good.status == R.DECIDED, good.reason
            note = good.data["target"]["name"]["note"]
            assert PAPER in note and "Q200 does not carry it" in note
        elsewhere = {"value": "a city", "quotes": [q(WP + "Chania", "Chania is a city")]}
        for labels in ({"ar": arabic}, {"en": descriptor}):
            other = got(labels, name=elsewhere)
            assert other.status == R.HELD and "is no English label or alias of Q200" in other.reason
        carried = got({"en": "Kydonia"})
        assert carried.data["target"]["name"]["note"] == "'Kydonia' is a name of Q200"

    def test_the_record_s_own_scholarly_page_may_stay(self) -> None:
        """Kilmashogue and El Oso: the record cited the monument's page while its item and article were the
        village's, and the re-check refused the weaker page given instead (2026-12-23)."""
        ctx = {**context(), "source_url": PAPER}
        assert parse(answer(target=d83()), ctx).target.source_url.value == PAPER
        town = WP + "Chania"
        cell = {"value": town, "quotes": [q(town, "Chania")]}
        with pytest.raises(RT.AnswerError, match="current source_url"):
            parse(answer(target=d83(source_url=cell)), {**ctx, "source_url": town})

    def test_the_record_s_own_name_may_stay_and_the_re_check_is_asked_about_it(
        self, paper: Q.Library
    ) -> None:
        """Stenseby Passage Grave: its item has a Danish label only, and the Danish name was refused."""
        own = {"value": "Chania", "quotes": [q(PAPER, "Kydonia")]}  # the page names it in Danish
        for over in ({}, {"qid": target()["qid"]}):
            out = decide(answer(target=d83(name=own, **over)), paper)
            assert out.status == R.DECIDED, out.reason
            assert out.data["target"]["name"]["note"] == RT.KEPT_NAME
            row = {"site_id": CHANIA, "status": out.status, "data": out.data}
            (got,) = RT.recheck_questions([R.Question(CHANIA, context())], {CHANIA: row})
            assert "The proposal keeps the record's name" in RT.render_recheck(got.context)
        with pytest.raises(R.AnswerError, match="word for word"):
            parse(answer(target=d83(name={**own, "value": "Hania"})))

    def test_its_latin_label_in_any_language_attests_the_name(self) -> None:
        ent = {"labels": {"tr": {"value": "Höyük"}, "en": {"value": "Mound"},
                          "ar": {"value": "كيدونيا"}},
               "aliases": {"de": [{"value": "Hügel"}], "el": [{"value": "Κυδωνία"}]}}  # fmt: skip
        assert RT.attested_names(ent, None) == {"Höyük", "Mound", "Hügel"}
        assert RT.attested_names(ent, "Mound (Crete)") == {"Mound", "Mound (Crete)"}

    def test_the_re_check_searches_for_what_the_proposal_says_is_missing(
        self, paper: Q.Library
    ) -> None:
        def asked(data: dict[str, Any]) -> str:
            out = decide(data, paper)
            row = {"site_id": CHANIA, "status": out.status, "data": out.data}
            (got,) = RT.recheck_questions([R.Question(CHANIA, context())], {CHANIA: row})
            return RT.render_recheck(got.context)

        none = asked(answer(target=d83()))
        assert "has no Wikidata item and no English Wikipedia article of its own" in none
        assert "target.qid: none  (no Wikidata item of its own (D83))" in none
        assert "the item's own label" not in none
        assert f'  the point is quoted: "{PAPER_POINT}" - {PAPER}' in none
        assert "Is the page the point is quoted from a scholarly one" in none
        mixed = asked(answer(target=d83(qid=target()["qid"])))
        assert "has no English Wikipedia article of its own" in mixed
        assert "the item's own label and description: 'Kydonia'" in mixed
        assert "the point is quoted" not in mixed
        assert "of its own: search" not in asked(answer())


# ------------------------------------------------------------------------------ the two lists
def rechecked(verdict: str = "CONFIRM") -> dict[str, Any]:
    return {"site_id": CHANIA, "status": R.DECIDED, "round": "r1",
            "data": {"verdict": verdict, "why": "w", "quotes": [q(WP + "Kydonia", KYDONIA_TEXT)]}}  # fmt: skip


class TestUndecided:
    def test_it_holds_the_site_with_its_reason(self, library: Q.Library) -> None:
        why = "The text names Gilching and Schoengeising; no page says which one is meant."
        got = decide(answer("UNDECIDED", why=why), library)
        assert (got.status, got.reason) == (R.HELD, f"undecided: {why}")
        with pytest.raises(R.AnswerError, match="target is null"):
            parse(answer("UNDECIDED", target=target()))

    def test_the_first_contract_did_not_know_it(self) -> None:
        old = {k: v for k, v in context().items() if k != "contract"}
        data = {k: v for k, v in answer("UNDECIDED").items() if k != "modern_text"}
        with pytest.raises(R.AnswerError, match="is not one of KEEP, RETARGET, RETIRE, MERGE$"):
            parse(data, old)


class TestTheModernText:
    MODERN = "a city on the island of Crete"

    def test_the_clause_is_a_part_of_the_description_shown(self, library: Q.Library) -> None:
        got = decide(answer("KEEP", modern_text=self.MODERN), library)
        assert got.data["modern_text"] == self.MODERN
        assert decide(answer("KEEP"), library).data["modern_text"] is None
        with pytest.raises(R.AnswerError, match="does not hold it word for word"):
            parse(answer("KEEP", modern_text="a port with a harbour"))
        with pytest.raises(R.AnswerError, match="modern_text"):
            parse(answer("KEEP", modern_text="a port"), context(description=None))

    def test_the_question_shows_the_whole_description(self) -> None:
        text = "Chania is a city. " + "x" * 600 + " It has 100,000 inhabitants."
        ctx = context_of(description=text[:600], description_full=text, description_chars=len(text))
        shown = RT.render_web(ctx)
        assert text in shown and f"first {len(text)} of {len(text)} characters" in shown
        clause = "It has 100,000 inhabitants."
        assert parse(answer("KEEP", modern_text=clause), ctx).modern_text == clause

    def test_the_records_that_stay_are_listed_for_the_text_and_image_lanes(self) -> None:
        def web(verdict: str, modern: str | None) -> dict[str, Any]:
            return {"status": R.DECIDED, "data": {"verdict": verdict, "modern_text": modern}}

        webs = {
            "a": web("KEEP", self.MODERN),
            "b": web("KEEP", None),
            "c": web("RETARGET", self.MODERN),
            "d": web("RETARGET", self.MODERN),
            "e": web("RETARGET", self.MODERN),
        }
        final = RT.final_state(webs, {"c": rechecked(), "d": rechecked("REJECT")})
        got = RT.modern_texts(final, webs, {s: s.upper() for s in webs})
        assert [(r["site_id"], r["name"], r["state"]) for r in got] == [
            ("a", "A", "keep"), ("d", "D", "rejected")
        ]  # fmt: skip
        assert got[0]["modern_text"] == self.MODERN


class TestTheRetirements:
    def test_a_confirmed_retirement_carries_both_answers_and_their_quotes(self) -> None:
        web = {
            "site_id": CHANIA, "status": R.DECIDED,
            "data": {"verdict": "RETIRE", "why": "Nothing ancient.",
                     "quotes": [{**q(WP + "Chania", "Chania is a city"), "outcome": "found"}]},
        }  # fmt: skip
        files = (lambda d: Path("C:/h/web.txt"), lambda d: Path("C:/h/second.txt"))
        assert RT.retirements({CHANIA: web}, {CHANIA: rechecked()}, files) == [
            {
                "site_id": CHANIA,
                "verdict": "RETIRE",
                "reason": "Nothing ancient.",
                "first": {"answer_path": "C:/h/web.txt", **q(WP + "Chania", "Chania is a city")},
                "second": {"answer_path": "C:/h/second.txt", **q(WP + "Kydonia", KYDONIA_TEXT)},
            }
        ]
        assert RT.retirements({CHANIA: web}, {CHANIA: rechecked("REJECT")}, files) == []
        assert RT.retirements({CHANIA: web}, {}, files) == []
