"""D20: the scope window question, its answer shape, the gates, the re-check and the plan.

DB-less and offline (`identity_b_fixtures`). The entries are the kinds the window holds: a fort dated
1837 by a withdrawn field wave, a museum, a pending site in the Americas and a footpath opened in 2003.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from identity import common  # noqa: E402
from identity import rounds as R  # noqa: E402
from identity import scope_judge as SJ  # noqa: E402
from mechanical import apply as A  # noqa: E402
from mechanical import identity_lanes as IL  # noqa: E402
from mechanical import lane as L  # noqa: E402
from mechanical import period_fix as PF  # noqa: E402
from mechanical import plan as MP  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from tests.remediation.identity_b_fixtures import html, store  # noqa: E402

FORT = "a1000000-0000-4000-8000-000000000001"
MUSEUM = "a1000000-0000-4000-8000-000000000002"
PENDING = "a1000000-0000-4000-8000-000000000003"
PATH_ = "a1000000-0000-4000-8000-000000000004"
FORT_PAGE = "https://example.org/ali-masjid"
FORT_TEXT = "Ali Masjid fort was built by the British in 1837."
OTHER_PAGE = "https://example.net/khyber"
OTHER_TEXT = "The Khyber fort dates from the nineteenth century."
WIKI = "https://en.wikipedia.org/wiki/Ali_Masjid"
WIKIDATA = "https://www.wikidata.org/wiki/Q42"
WIKI_TEXT = "Ali Masjid is a fort in the Khyber Pass."
WD_TEXT = "Ali Masjid fort in Pakistan"
#: When the web answer, its re-check and a web answer of a later moved round were given.
WEB_AT = "2026-10-09T02:00:00+00:00"
RECHECK_AT = "2026-10-09T03:00:00+00:00"
LATER_AT = "2026-10-20T02:00:00+00:00"
#: The database's clock: when the discovery of `context` was read (its `exported_at`), when a plan
#: read production (`live_row`), and a discovery read after that plan.
ASKED_FROM = "2026-10-08 20:35:11+00"
PLAN_READ_AT = "2026-10-12 08:00:00.5+00"
READ_AFTER = "2026-10-12 08:00:00.500001+00"


def q(url: str, text: str) -> dict[str, str]:
    return {"url": url, "quote": text}


def record(sid: str = FORT, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": sid,
        "name": "Ali Masjid Fort",
        "country": "Pakistan",
        "site_type": "Fortress/citadel",
        "lat": 34.0,
        "lon": 71.2,
        "groups": ["outside_window"],
        "museum_question": False,
        "scope_status": None,
        "scope_reason": None,
        "period_start": 1837,
        "period_end": None,
        "period_name": "> 500 AD",
        "date_used": 1837,
        "origin": "fields-wd3",
        "recheck_d10": True,
        "period_writes": {
            "period_start": {
                "run_stamp": "2026-10-04_fields-wd3-s022",
                "family": "fields-wd3",
                "confidence": "one_source",
                "old": None,
                "new": "1837",
                "models": "minimax/MiniMax",
                "reverted": False,
                "applied_at": "t",
            }
        },
        "description": "Ali Masjid is a fort in the Khyber Pass.",
        "source_url": WIKI,
        "images": 3,
    }
    base.update(over)
    return base


def context(sid: str = FORT, **over: Any) -> dict[str, Any]:
    rec = record(sid, **{k: v for k, v in over.items() if k in record()})
    ctx = SJ.site_context(
        rec,
        {"wikidata_qid": ["Q42"], "enwiki_title": ["Ali Masjid"]},
        [{"lang": "en", "title": "Ali Masjid", "path": "C:/cache/en/x.json"}],
        ASKED_FROM,
    )
    ctx.update({k: v for k, v in over.items() if k not in record()})
    return ctx


def answer(verdict: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "site_id": FORT,
        "verdict": verdict,
        "why": "The sources date it.",
        "period_start": None,
        "found_start": None,
        "kind": None,
        "quotes": [q(FORT_PAGE, FORT_TEXT)],
    }
    base.update(
        {
            "PERIOD_WRONG": {"period_start": 300},
            "OUT_OF_WINDOW": {"found_start": 1837},
            "MUSEUM_KEEP": {},
            "NOT_A_SITE": {
                "kind": "modern",
                "quotes": [q(FORT_PAGE, FORT_TEXT), q(OTHER_PAGE, OTHER_TEXT)],
            },
            "MEDIEVAL_SUBJECT": {"kind": "crusader"},
        }[verdict]
    )
    base.update(over)
    return base


def parse(data: dict[str, Any], ctx: dict[str, Any] | None = None) -> SJ.Answer:
    return SJ.parse_web(json.dumps(data), ctx or context())


# ------------------------------------------------------------------------------ the context
class TestTheContext:
    def test_the_context_holds_the_region_the_cutoff_and_the_provenance(self) -> None:
        ctx = context()
        assert (ctx["region"], ctx["cutoff"]) == ("rest of world", 1500)  # D58: Asia keeps 1500
        assert ctx["label_borderline"] is False
        assert ctx["recheck_d10"] and ctx["period_writes"]["period_start"]["family"] == "fields-wd3"
        assert ctx["qids"] == ["Q42"] and ctx["cache"][0]["title"] == "Ali Masjid"
        json.dumps(ctx)

    @pytest.mark.parametrize(
        ("lon", "country", "region", "cutoff"),
        [(-70.0, "Peru", "Americas", 1500), (143.0, "Australia", "Oceania", 1500), (71.2, "Pakistan", "rest of world", 1500),
         (-1.5, "England", "medieval Old World", 500), (35.6, "Lebanon", "rest of world", 1500), (40.9, "Türkiye", "rest of world", 1500), (33.4, "Cyprus", "medieval Old World", 500)],
    )  # fmt: skip
    def test_the_cutoff_follows_the_dates_module_s_region_rule(
        self, lon: float, country: str, region: str, cutoff: int
    ) -> None:
        assert SJ.cutoff_of(record(lon=lon, country=country, lat=-20.0)) == (region, cutoff)

    def test_a_record_without_a_longitude_has_no_window(self) -> None:
        with pytest.raises(common.IdentityError, match="no longitude"):
            SJ.cutoff_of(record(lon=None))
        assert SJ.cutoff_of(record(country=None)) == ("Old World, country unknown", 500)
        unplaced = SJ.render_web(context(country=None))
        assert (
            "an Old World entry whose country is not stored or not recognised: 500 AD" in unplaced
        )

    def test_the_context_says_whether_the_label_decides(self) -> None:
        assert context(groups=["label_borderline"])["label_borderline"] is True
        assert context(groups=["outside_window", "pending"])["label_borderline"] is False


class TestTheQuestion:
    def test_the_prompt_says_the_window_the_provenance_and_the_verdicts(self) -> None:
        text = SJ.render_web(context())
        assert "prompt scope-window-v2" in text
        assert (
            "The map covers the rest of world through 1500 AD (the rest of the world - Asia, "
            "Africa and the Near East outside Byzantium: 1500 AD)" in text
        )
        assert "Only the medieval Old World of Europe, Byzantium and the Vikings is out" in text
        assert "THE LABEL" not in text, "only a borderline entry gets the label note"
        assert "MEDIEVAL_SUBJECT not for this entry" in text
        assert "here 1837" in text and "do NOT trust it" in text
        assert "withdrawn by owner decision D10" in text
        assert (
            "period_start: None -> '1837' by fields-wd3 (one_source, models minimax/MiniMax)"
            in text
        )
        assert 'en.wikipedia "Ali Masjid": C:/cache/en/x.json' in text
        assert "its date 1837 lies past the cutoff 1500 AD" in text
        assert "never answer it" in text, "an entry that is no museum never gets MUSEUM_KEEP"
        assert "at least 2 different websites" in text
        assert (
            '"verdict": "PERIOD_WRONG | OUT_OF_WINDOW | MUSEUM_KEEP | NOT_A_SITE | MEDIEVAL_SUBJECT"'
            in text
        )

    def test_a_european_entry_has_the_500_cutoff_and_a_borderline_one_the_label(self) -> None:
        europe = SJ.render_web(context(country="England", lon=-1.5, lat=52.6))
        assert "The map covers the medieval Old World through 500 AD" in europe
        assert "Europe and Byzantium (Cyprus): 500 AD" in europe
        niha = context(
            country="Lebanon", lon=35.6, lat=33.6, period_start=975, date_used=975,
            groups=["label_borderline"],
        )  # fmt: skip
        text = SJ.render_web(niha)
        assert "THE LABEL (owner decision D58): this entry lies in Lebanon" in text
        assert "a Crusader site (1099-1291)" in text and "Mamluk" in text
        assert "Anatolia and Thrace until 1453" in text and "Seljuk" in text and "Artuqid" in text
        assert "it lies in Lebanon and is dated 975: the label, not the region" in text
        assert "MEDIEVAL_SUBJECT the entry's subject is of the medieval Old World" in text
        assert "pending or label-borderline - already right" in text

    def test_a_museum_may_be_kept_and_an_americas_entry_has_the_later_cutoff(self) -> None:
        museum = context(MUSEUM, museum_question=True, groups=["outside_window"])
        text = SJ.render_web(museum)
        assert "the entry is a Museum that exhibits ancient material" in text
        assert "it is a Museum: the museum rule" in text
        americas = SJ.render_web(context(PENDING, lon=-70.0, country="Peru", lat=-12.0))
        assert "Americas and Oceania: 1500 AD" in americas

    def test_a_pending_entry_and_the_footpath_say_why_they_are_asked(self) -> None:
        pending = context(
            PENDING,
            groups=["pending"],
            scope_status="pending",
            scope_reason="Natural or man-made is disputed",
        )
        assert "left it pending: Natural or man-made is disputed" in SJ.render_web(pending)
        path = context(PATH_, groups=["outside_window", "hadrians_wall_path"])
        assert "a footpath opened in 2003" in SJ.render_web(path)

    def test_a_site_of_the_review_is_asked_without_the_reviewer_s_finding(self) -> None:
        text = SJ.render_web(context(groups=["site_review"], period_start=-500, date_used=-500))
        assert "a review of every entry could not tell whether it belongs on the map" in text

    def test_a_re_ask_shows_why_and_the_prompt_is_a_pure_function_of_the_context(self) -> None:
        text = SJ.render_web(context(), "quotes: a quote does not count")
        assert "AN EARLIER ANSWER TO THIS QUESTION WAS NOT COUNTED" in text
        assert SJ.render_web(context()) == SJ.render_web(json.loads(json.dumps(context())))

    def test_the_questions_come_from_the_discovery_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tests.remediation.identity_fixtures import export_of, ext, site

        shown = site(id=FORT)
        monkeypatch.setattr(
            SJ.export, "load_export",
            lambda path: export_of([shown], ext_ids=[ext(FORT, "wikidata_qid", "Q42")]),
        )  # fmt: skip
        (tmp_path / "SCOPE_WINDOW.jsonl").write_text(json.dumps(record()) + "\n", encoding="utf-8")
        cache = tmp_path / "wiki_cache"
        cache.mkdir()
        (cache / "INDEX.jsonl").write_text(
            json.dumps({"site_id": FORT, "lang": "en", "title": "Ali Masjid", "file": "en\\a.json"})
            + "\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(SJ, "wiki_cache_dir", lambda root=None: cache)
        (got,) = SJ.questions(tmp_path)
        assert got.site_id == FORT and got.context["qids"] == ["Q42"]
        assert got.context["cache"][0]["path"] == (cache / "en" / "a.json").as_posix()


# ------------------------------------------------------------------------------ the answer shape
class TestTheAnswerShape:
    @pytest.mark.parametrize("verdict", SJ.VERDICTS)
    def test_each_verdict_parses_with_its_own_field(self, verdict: str) -> None:
        ctx = context(
            museum_question=verdict == "MUSEUM_KEEP",
            label_borderline=verdict == "MEDIEVAL_SUBJECT",
        )
        got = parse(answer(verdict), ctx)
        assert got.verdict == verdict
        assert (got.period_start, got.found_start, got.kind) == {
            "PERIOD_WRONG": (300, None, None),
            "OUT_OF_WINDOW": (None, 1837, None),
            "MUSEUM_KEEP": (None, None, None),
            "NOT_A_SITE": (None, None, "modern"),
            "MEDIEVAL_SUBJECT": (None, None, "crusader"),
        }[verdict]

    @pytest.mark.parametrize(
        ("verdict", "over", "match"),
        [
            ("PERIOD_WRONG", {"period_start": None}, "period_start must be set for PERIOD_WRONG"),
            ("PERIOD_WRONG", {"found_start": 1900}, "found_start must be null"),
            ("PERIOD_WRONG", {"period_start": 1501}, "is past the cutoff 1500"),
            ("PERIOD_WRONG", {"period_start": "300"}, "is not a year"),
            ("PERIOD_WRONG", {"period_start": True}, "is not a year"),
            ("PERIOD_WRONG", {"period_start": 5000}, "is not a year"),
            ("OUT_OF_WINDOW", {"found_start": 1500}, "is not past the cutoff 1500"),
            ("MEDIEVAL_SUBJECT", {}, "is for a label-borderline entry"),
            ("MEDIEVAL_SUBJECT", {"kind": None}, "kind must be set for MEDIEVAL_SUBJECT"),
            ("MEDIEVAL_SUBJECT", {"found_start": 1100}, "found_start must be null"),
            ("OUT_OF_WINDOW", {"found_start": None}, "found_start must be set for OUT_OF_WINDOW"),
            ("OUT_OF_WINDOW", {"kind": "modern"}, "kind must be null"),
            ("MUSEUM_KEEP", {}, "is for an entry of type Museum"),
            ("MUSEUM_KEEP", {"period_start": 1}, "all three are null"),
            ("NOT_A_SITE", {"kind": "hoax"}, "is not one of"),
            ("NOT_A_SITE", {"kind": None}, "kind must be set for NOT_A_SITE"),
            ("NOT_A_SITE", {"quotes": [q(FORT_PAGE, FORT_TEXT)]}, "at least 2 websites"),
            (
                "NOT_A_SITE",
                {"quotes": [q(WIKI, WIKI_TEXT), q(WIKIDATA, WD_TEXT)]},
                "at least 2 websites",
            ),
            ("OUT_OF_WINDOW", {"quotes": []}, "needs at least 1 quote"),
            ("OUT_OF_WINDOW", {"verdict": "KEEP"}, "verdict .KEEP. is not one of"),
            ("OUT_OF_WINDOW", {"site_id": MUSEUM}, "is not this question's"),
            ("OUT_OF_WINDOW", {"why": ""}, "trimmed, non-empty"),
            ("OUT_OF_WINDOW", {"why": "x" * 601}, "longer than 600"),
        ],
    )  # fmt: skip
    def test_every_rule_an_answer_can_break_on_its_own(
        self, verdict: str, over: dict[str, Any], match: str
    ) -> None:
        data = answer(verdict)
        data.update(over)
        with pytest.raises(R.AnswerError, match=match):
            parse(data)

    def test_the_americas_cutoff_applies_to_an_americas_entry(self) -> None:
        ctx = context(PENDING, lon=-70.0, country="Peru", lat=-12.0)
        assert (
            parse(answer("PERIOD_WRONG", site_id=PENDING, period_start=1400), ctx).period_start
            == 1400
        )
        with pytest.raises(R.AnswerError, match="past the cutoff 1500"):
            parse(answer("PERIOD_WRONG", site_id=PENDING, period_start=1501), ctx)

    def test_a_medieval_subject_names_one_of_its_kinds(self) -> None:
        ctx = context(label_borderline=True)
        for kind in ("byzantine", "crusader", "norse"):
            assert parse(answer("MEDIEVAL_SUBJECT", kind=kind), ctx).kind == kind
        with pytest.raises(R.AnswerError, match="is not one of"):
            parse(answer("MEDIEVAL_SUBJECT", kind="modern"), ctx)

    def test_a_european_entry_has_the_500_cutoff(self) -> None:
        ctx = context(country="England", lon=-1.5, lat=52.6)
        with pytest.raises(R.AnswerError, match="is past the cutoff 500"):
            parse(answer("PERIOD_WRONG", period_start=501), ctx)
        assert parse(answer("OUT_OF_WINDOW", found_start=501), ctx).found_start == 501

    def test_a_museum_keep_for_a_museum_parses(self) -> None:
        assert parse(answer("MUSEUM_KEEP"), context(museum_question=True)).verdict == "MUSEUM_KEEP"

    def test_the_cited_urls(self) -> None:
        got = parse(answer("NOT_A_SITE"))
        assert SJ.cited(got, {}) == {FORT_PAGE, OTHER_PAGE}


# ------------------------------------------------------------------------------ the gates
@pytest.fixture
def library(tmp_path: Path) -> Q.Library:
    pages = tmp_path / "pages"
    store(pages, FORT_PAGE, html(FORT_TEXT))
    store(pages, OTHER_PAGE, html(OTHER_TEXT))
    store(pages, WIKI, html(WIKI_TEXT))
    store(pages, WIKIDATA, html(WD_TEXT))
    return Q.Library(REPO, pages)


def decide(
    data: dict[str, Any], library: Q.Library, ctx: dict[str, Any] | None = None
) -> R.Outcome:
    c = ctx or context(
        museum_question=data["verdict"] == "MUSEUM_KEEP",
        label_borderline=data["verdict"] == "MEDIEVAL_SUBJECT",
    )
    return SJ.decide_web(parse(data, c), c, R.Env(library, {}))


class TestTheGates:
    @pytest.mark.parametrize("verdict", SJ.VERDICTS)
    def test_a_verdict_whose_quotes_are_found_is_decided(
        self, verdict: str, library: Q.Library
    ) -> None:
        got = decide(answer(verdict), library)
        assert got.status == R.DECIDED, got.reason
        assert all(x["outcome"] == "found" for x in got.data["quotes"])
        assert got.data["verdict"] == verdict

    def test_a_quote_the_page_does_not_hold_holds_the_site(self, library: Q.Library) -> None:
        got = decide(
            answer("OUT_OF_WINDOW", quotes=[q(FORT_PAGE, "Ali Masjid was built in 900.")]), library
        )
        assert got.status == R.HELD and got.reason.startswith("quotes: a quote does not count")

    def test_a_not_a_site_stands_on_two_websites_that_are_found(self, library: Q.Library) -> None:
        bad = answer(
            "NOT_A_SITE", quotes=[q(FORT_PAGE, FORT_TEXT), q(OTHER_PAGE, "nothing of the kind")]
        )
        got = decide(bad, library)
        assert got.status == R.HELD and "a quote does not count" in got.reason

    def test_two_pages_of_one_website_are_one_website(self, library: Q.Library) -> None:
        store(library.pages, FORT_PAGE + "2", html(FORT_TEXT))
        data = answer("NOT_A_SITE", quotes=[q(FORT_PAGE, FORT_TEXT), q(FORT_PAGE + "2", FORT_TEXT)])
        with pytest.raises(R.AnswerError, match="at least 2 websites"):
            parse(data)


# ------------------------------------------------------------------------------ the re-check
def web_decision(
    library: Q.Library, verdict: str, sid: str = FORT, **ctx_over: Any
) -> dict[str, Any]:
    out = decide(
        answer(verdict, site_id=sid),
        library,
        context(
            sid,
            museum_question=verdict == "MUSEUM_KEEP",
            label_borderline=verdict == "MEDIEVAL_SUBJECT",
            **ctx_over,
        ),
    )
    return {"site_id": sid, "status": out.status, "reason": out.reason, "round": "r1",
            "answered_by": "web_verifier:r1-b01", "data": out.data}  # fmt: skip


class TestTheRecheck:
    def test_it_asks_every_decided_retirement_and_nothing_else(self, library: Q.Library) -> None:
        asked = [R.Question(s, context(s)) for s in (FORT, MUSEUM, PENDING, PATH_)]
        decisions = {
            FORT: web_decision(library, "OUT_OF_WINDOW"),
            MUSEUM: web_decision(library, "MUSEUM_KEEP", MUSEUM),
            PENDING: web_decision(library, "NOT_A_SITE", PENDING),
            PATH_: {**web_decision(library, "OUT_OF_WINDOW", PATH_), "status": R.HELD},
        }
        got = SJ.recheck_questions(asked, decisions)
        assert [x.site_id for x in got] == [FORT, PENDING]
        assert got[0].context["proposal"]["found_start"] == 1837
        assert got[1].context["proposal"]["kind"] == "modern"
        period = {FORT: web_decision(library, "PERIOD_WRONG")}
        assert SJ.recheck_questions(asked[:1], period) == []
        label = {FORT: web_decision(library, "MEDIEVAL_SUBJECT")}
        (medieval,) = SJ.recheck_questions(asked[:1], label)
        assert medieval.context["proposal"]["kind"] == "crusader"
        text = SJ.render_recheck(medieval.context)
        assert "kind: crusader" in text and "a Byzantine site of the empire's rule" in text
        assert "only reused stays" in text

    def test_the_prompt_asks_to_refute_a_retirement_and_says_what_a_410_is(
        self, library: Q.Library
    ) -> None:
        ask = SJ.recheck_questions(
            [R.Question(FORT, context())], {FORT: web_decision(library, "OUT_OF_WINDOW")}
        )
        text = SJ.render_recheck(ask[0].context)
        assert "try to REFUTE" in text and "becomes a 410" in text
        assert "found_start: 1837" in text and FORT_TEXT in text
        assert "no source dates any part of it at or before the cutoff" in text
        assert "do not trust it: it was written by a withdrawn field wave" in text
        ask2 = SJ.recheck_questions(
            [R.Question(FORT, context())], {FORT: web_decision(library, "NOT_A_SITE")}
        )
        text2 = SJ.render_recheck(ask2[0].context)
        assert "kind: modern" in text2 and "this entry is no archaeological site" in text2

    def test_a_confirmation_needs_a_found_quote_a_rejection_needs_a_reason(
        self, library: Q.Library
    ) -> None:
        ctx = {"site_id": FORT, "proposal": {"verdict": "OUT_OF_WINDOW"}}
        raw = {
            "site_id": FORT,
            "verdict": "CONFIRM",
            "why": "read",
            "quotes": [q(FORT_PAGE, FORT_TEXT)],
        }
        review = SJ.parse_recheck(json.dumps(raw), ctx)
        assert SJ.decide_recheck(review, ctx, R.Env(library, {})).status == R.DECIDED
        bad = SJ.Review(FORT, "CONFIRM", "w", (q(FORT_PAGE, "no such text"),))
        assert SJ.decide_recheck(bad, ctx, R.Env(library, {})).status == R.HELD
        with pytest.raises(R.AnswerError, match="needs at least 1 quote"):
            SJ.parse_recheck(json.dumps({**raw, "quotes": []}), ctx)
        assert (
            SJ.parse_recheck(json.dumps({**raw, "verdict": "REJECT", "quotes": []}), ctx).verdict
            == "REJECT"
        )
        with pytest.raises(R.AnswerError, match="not CONFIRM or REJECT"):
            SJ.parse_recheck(json.dumps({**raw, "verdict": "KEEP"}), ctx)

    def test_the_final_state_of_each_kind_of_verdict(self) -> None:
        def d(verdict: str, status: str = R.DECIDED) -> dict[str, Any]:
            return {"status": status, "answered_at": WEB_AT, "data": {"verdict": verdict}}

        web = {"a": d("PERIOD_WRONG"), "b": d("OUT_OF_WINDOW"), "c": d("NOT_A_SITE"),
               "e": d("MUSEUM_KEEP"), "f": d("OUT_OF_WINDOW", R.HELD), "g": d("NOT_A_SITE")}  # fmt: skip
        second = {"b": d("CONFIRM"), "c": d("REJECT"), "g": d("CONFIRM", R.HELD)}
        got = {r["site_id"]: r["state"] for r in SJ.final_state(web, second)}
        assert got == {
            "a": "kept",
            "b": "confirmed",
            "c": "rejected",
            "e": "kept",
            "f": "held",
            "g": "waiting-for-recheck",
        }

    def test_a_re_check_answered_before_the_web_answer_confirms_nothing_of_it(self) -> None:
        """A site asked again after its entry moved (`export-moved`): the confirmation of its first
        answer read another proposal, so the new retirement waits for a re-check of its own; a keep
        needs none, and a re-check given in the same second as the web answer is not before it."""
        again = {**decision_for("NOT_A_SITE"), "answered_at": LATER_AT, "round": "r4"}
        old = {FORT: confirm()}
        assert SJ.precedes(confirm(), again) and not SJ.precedes(confirm(), decision_for("x"))
        assert [r["state"] for r in SJ.final_state({FORT: again}, old)] == ["waiting-for-recheck"]
        assert SJ.stale_rechecks({FORT: again}, old) == {FORT: "scope-window-web r4"}
        new = {FORT: {**confirm(), "answered_at": "2026-10-20T03:00:00+00:00"}}
        assert [r["state"] for r in SJ.final_state({FORT: again}, new)] == ["confirmed"]
        assert SJ.stale_rechecks({FORT: again}, new) == {}
        same = {FORT: {**confirm(), "answered_at": LATER_AT}}
        assert [r["state"] for r in SJ.final_state({FORT: again}, same)] == ["confirmed"]
        kept = {**decision_for("PERIOD_WRONG"), "answered_at": LATER_AT}
        assert [r["state"] for r in SJ.final_state({FORT: kept}, old)] == ["kept"]

    def test_only_a_decided_retirement_with_an_earlier_re_check_is_re_checked_again(self) -> None:
        late = {"answered_at": LATER_AT, "round": "r4"}
        web = {
            FORT: {**decision_for("OUT_OF_WINDOW"), **late},
            MUSEUM: {**decision_for("PERIOD_WRONG", MUSEUM), **late},
            PENDING: {**decision_for("NOT_A_SITE", PENDING), **late, "status": R.HELD},
            PATH_: {**decision_for("NOT_A_SITE", PATH_), **late},
        }
        second = {s: confirm(s) for s in (FORT, MUSEUM, PENDING)}
        assert SJ.stale_rechecks(web, second) == {FORT: "scope-window-web r4"}, (
            "a keep needs no re-check, a held answer proposes nothing, and a site the re-check "
            "never read is asked by the follow-on round"
        )


# ------------------------------------------------------------------------------ the plan
def decision_for(verdict: str, sid: str = FORT, **over: Any) -> dict[str, Any]:
    quotes = [{**q(FORT_PAGE, FORT_TEXT), "outcome": "found", "detail": "visible text"}]
    if verdict == "NOT_A_SITE":
        quotes.append({**q(OTHER_PAGE, OTHER_TEXT), "outcome": "found", "detail": "visible text"})
    data = {
        "verdict": verdict, "why": "The sources date it.", "quotes": quotes, "kind": None,
        "period_start": 300 if verdict == "PERIOD_WRONG" else None,
        "found_start": 1837 if verdict == "OUT_OF_WINDOW" else None,
    }  # fmt: skip
    if verdict == "NOT_A_SITE":
        data["kind"] = "modern"
    if verdict == "MEDIEVAL_SUBJECT":
        data["kind"] = "crusader"
    data.update(over)
    return {
        "site_id": sid,
        "status": R.DECIDED,
        "round": "r1",
        "answered_by": "web_verifier:r1-b01",
        "model": "anthropic/claude-fable-5-2 (Claude Code agent)",
        "answered_at": WEB_AT,
        "data": data,
    }


def confirm(sid: str = FORT) -> dict[str, Any]:
    return {"site_id": sid, "status": R.DECIDED, "round": "r1", "answered_by": "adversarial:r1-b01",
            "answered_at": RECHECK_AT,
            "data": {"verdict": "CONFIRM", "why": "read the pages", "quotes": []}}  # fmt: skip


def live_row(sid: str = FORT, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "site_id": sid, "source_id": "ancient_nerds", "name": "Ali Masjid Fort",
        "site_type": "Fortress/citadel", "country": "Pakistan", "lat": 34.0, "lon": 71.2,
        "period_start": 1837, "period_end": None, "scope_status": None, "scope_reason": None,
        "read_at": PLAN_READ_AT,
        "premise": "Ali Masjid Fort | Fortress/citadel | 34.0 | 71.2 | Pakistan | 1837 | NULL",
    }  # fmt: skip
    row.update(over)
    return row


ASKED = {FORT: context(FORT), MUSEUM: context(MUSEUM, museum_question=True, name="Museum")}


def build(
    final: dict[str, Any], live: dict[str, Any], asked: dict[str, Any] | None = None, **kw: Any
) -> SJ.ScopePlan:
    return SJ.build(
        final, kw.get("rechecks", {FORT: confirm()}), asked or ASKED, live, "2026-10-12"
    )


class TestThePlan:
    def test_an_out_of_window_site_is_retired_with_the_documented_reason(self) -> None:
        plan = build({FORT: decision_for("OUT_OF_WINDOW")}, {FORT: live_row()})
        cells = {c.column: c for c in plan.changes}
        assert (cells["scope_status"].old_value, cells["scope_status"].new_value) == (
            None,
            "retired",
        )
        assert (
            cells["scope_reason"].new_value
            == f"E3: period_start 1837 is past the cutoff; {FORT_TEXT}"
        )
        assert cells["scope_status"].premise == live_row()["premise"]
        sources = [e["source"] for e in cells["scope_reason"].evidence]
        assert sources == [FORT_PAGE, "web_verifier:r1-b01", "adversarial:r1-b01"]
        assert plan.skipped == [] and plan.sites == [FORT]

    def test_the_quotes_of_both_readers_are_in_the_evidence(self) -> None:
        second = confirm()
        second["data"]["quotes"] = [
            {**q(OTHER_PAGE, OTHER_TEXT), "outcome": "found", "detail": "visible text"}
        ]
        plan = build(
            {FORT: decision_for("OUT_OF_WINDOW")}, {FORT: live_row()}, rechecks={FORT: second}
        )
        for cell in plan.changes:
            quotes = [(e["url"], e["quote"]) for e in cell.evidence]
            assert (FORT_PAGE, FORT_TEXT) in quotes and (OTHER_PAGE, OTHER_TEXT) in quotes

    def test_a_not_a_site_is_retired_with_the_scope_review_s_reason(self) -> None:
        asked = {FORT: context(FORT, scope_status="pending", scope_reason="disputed")}
        live = live_row(scope_status="pending", scope_reason="disputed")
        plan = build({FORT: decision_for("NOT_A_SITE")}, {FORT: live}, asked)
        cells = {c.column: c for c in plan.changes}
        assert (cells["scope_status"].old_value, cells["scope_status"].new_value) == (
            "pending",
            "retired",
        )
        assert (
            cells["scope_reason"].new_value
            == "E3: not an archaeological site (modern): The sources date it."
        )
        assert cells["scope_reason"].old_value == "disputed"

    def test_an_in_scope_museum_can_be_retired_and_a_kept_one_is_not_written_twice(self) -> None:
        asked = {FORT: context(FORT, scope_status="in_scope", scope_reason="kept")}
        live = live_row(scope_status="in_scope", scope_reason="kept")
        retired = build({FORT: decision_for("NOT_A_SITE")}, {FORT: live}, asked)
        assert {
            (c.old_value, c.new_value) for c in retired.changes if c.column == "scope_status"
        } == {("in_scope", "retired")}
        asked_museum = {
            MUSEUM: context(
                MUSEUM,
                museum_question=True,
                name="Museum",
                scope_status="in_scope",
                scope_reason="x",
            )
        }
        same = SJ.build(
            {MUSEUM: decision_for("MUSEUM_KEEP", MUSEUM)}, {}, asked_museum,
            {MUSEUM: live_row(MUSEUM, name="Museum", scope_status="in_scope", scope_reason="x")}, "2026-10-12",
        )  # fmt: skip
        assert same.changes == [] and same.skipped[0]["reason"] == "already-decided"

    def test_a_medieval_subject_is_retired_with_the_label_s_reason_after_a_confirm(self) -> None:
        asked = {FORT: context(FORT, label_borderline=True)}
        plan = build({FORT: decision_for("MEDIEVAL_SUBJECT")}, {FORT: live_row()}, asked)
        cells = {c.column: c for c in plan.changes}
        assert cells["scope_status"].new_value == "retired"
        assert cells["scope_reason"].new_value == (
            f"D58: a medieval Old World subject (crusader): The sources date it.; {FORT_TEXT}"
        )
        with pytest.raises(MP.PlanError, match="only after a CONFIRM"):
            build({FORT: decision_for("MEDIEVAL_SUBJECT")}, {FORT: live_row()}, asked, rechecks={})

    def test_a_museum_keep_fills_the_status_from_null(self) -> None:
        plan = SJ.build(
            {MUSEUM: decision_for("MUSEUM_KEEP", MUSEUM)}, {}, {MUSEUM: ASKED[MUSEUM]},
            {MUSEUM: live_row(MUSEUM, name="Museum")}, "2026-10-12",
        )  # fmt: skip
        cells = {c.column: c for c in plan.changes}
        assert cells["scope_status"].new_value == "in_scope"
        assert cells["scope_reason"].new_value.startswith(
            "E3 museum rule: the museum exhibits ancient material;"
        )

    def test_a_wrong_period_keeps_the_entry_and_hands_the_year_to_the_period_lane(self) -> None:
        plan = build({FORT: decision_for("PERIOD_WRONG")}, {FORT: live_row()})
        cells = {c.column: c for c in plan.changes}
        assert cells["scope_status"].new_value == "in_scope"
        assert cells["scope_reason"].new_value.startswith(
            "E3: period_start 1837 is past the cutoff, but a source dates the start at 300;"
        )
        (hand,) = plan.period_wrong
        assert (hand["period_start"], hand["stored_period_start"], hand["recheck_d10"]) == (
            300,
            1837,
            True,
        )
        assert hand["quotes"][0]["url"] == FORT_PAGE and "period_fix.py wave" in hand["ask"]
        # the answer's stamp travels with the year: it is the evidence of the period lane's write
        assert (hand["answered_by"], hand["model"], hand["answered_at"], hand["why"]) == (
            "web_verifier:r1-b01",
            "anthropic/claude-fable-5-2 (Claude Code agent)",
            WEB_AT,
            "The sources date it.",
        )
        assert hand["label_borderline"] is False

    def test_the_period_lane_reads_the_hand_off_as_the_plan_writes_it(self, tmp_path: Path) -> None:
        stated = {
            **q(FORT_PAGE, "The first fort here dates to 300 AD."),
            "outcome": "found",
            "detail": "visible text",
        }
        asked = {FORT: context(FORT, label_borderline=True)}
        plan = build(
            {FORT: decision_for("PERIOD_WRONG", quotes=[stated])}, {FORT: live_row()}, asked
        )
        path = tmp_path / SJ.PERIOD_WRONG_FILE
        common.write_jsonl(path, plan.period_wrong)
        (row,) = PF.load_d20(path)
        assert set(row) == PF.D20_KEYS and row["label_borderline"] is True
        site = PF.Live(
            FORT, "Ali Masjid Fort", "Pakistan", "ancient_nerds", "in_scope", 34.0, 71.2, 1837,
            None, "1500+ AD",
        )  # fmt: skip
        decisions, refused, _ = PF.build_decisions({FORT: site}, {}, [], list_sha="", d20=[row])
        assert not refused and (decisions[0].rule, decisions[0].new_start) == ("d20-sourced", 300)

    def test_a_year_that_is_already_right_is_kept_without_a_hand_off(self) -> None:
        asked = {
            FORT: context(
                FORT,
                period_start=300,
                date_used=300,
                groups=["pending"],
                scope_status="pending",
                scope_reason="no date",
            )
        }
        live = live_row(period_start=300, scope_status="pending", scope_reason="no date")
        plan = build({FORT: decision_for("PERIOD_WRONG")}, {FORT: live}, asked)
        assert plan.period_wrong == []
        reason = next(c for c in plan.changes if c.column == "scope_reason").new_value
        assert reason.startswith("E3: kept in scope, a source dates the start at 300;")

    @pytest.mark.parametrize(
        ("live", "reason"),
        [
            (None, "gone"),
            (live_row(source_id="lyra"), "not-curated"),
            (live_row(name="Ali Masjid"), "entry-moved"),
            (live_row(period_start=1900), "entry-moved"),
            (live_row(lat=34.5), "entry-moved"),
            (live_row(scope_status="pending"), "entry-moved"),
            (live_row(scope_reason="x"), "entry-moved"),
        ],
    )
    def test_an_entry_that_moved_since_the_question_is_skipped_and_asked_again(
        self, live: dict[str, Any] | None, reason: str
    ) -> None:
        plan = build({FORT: decision_for("OUT_OF_WINDOW")}, {} if live is None else {FORT: live})
        assert plan.changes == [] and [s["reason"] for s in plan.skipped] == [reason]
        # the skip `export-moved` reads says when its plan read production, and no other does
        assert [s.get("read_at") for s in plan.skipped] == [
            PLAN_READ_AT if reason == "entry-moved" else None
        ]

    def test_a_retired_site_is_left_alone(self) -> None:
        asked = {FORT: context(FORT, scope_status="retired")}
        live = live_row(scope_status="retired")
        plan = build({FORT: decision_for("OUT_OF_WINDOW")}, {FORT: live}, asked)
        assert plan.changes == [] and plan.skipped[0]["reason"] == "already-retired"

    def test_a_d50_site_is_never_decided_here(self) -> None:
        """A question asked of a D50 site before it was shown as disputed writes nothing."""
        richat = "84b456ff-0b44-4d75-92a4-5cbe22026b95"
        asked = {richat: context(richat, scope_status="in_scope")}
        live = {richat: live_row(richat, scope_status="in_scope")}
        for verdict in ("NOT_A_SITE", "OUT_OF_WINDOW", "PERIOD_WRONG"):
            plan = SJ.build(
                {richat: decision_for(verdict, richat)},
                {richat: confirm(richat)},
                asked,
                live,
                "2026-10-12",
            )
            assert plan.changes == [] and plan.skipped[0]["reason"] == "d50-disputed", verdict

    @pytest.mark.parametrize(
        ("name", "country", "lat", "lon", "start"),
        [
            ("Ruins of Talamanca", "Spain", 40.74, -3.51, 860),
            ("Castle of Cola", "Portugal", 37.9, -8.26, 1000),
            ("Villaggio Bizantino", "Italy", 37.05, 14.7, 550),  # Sicily
            ("Venice", "Italy", 45.43, 12.33, 860),
        ],
    )
    def test_a_site_of_islamic_or_byzantine_europe_is_retired_like_any_european_site(
        self, name: str, country: str, lat: float, lon: float, start: int
    ) -> None:
        """X13 (2026-10-24, under D58; O15): al-Andalus, the Emirate of Sicily and Byzantine Sicily
        dated 500-1500 are medieval Europe. Their cutoff is 500 AD, an OUT_OF_WINDOW answer the
        re-check confirmed retires them, and nothing is skipped as an open question."""
        entry = {"name": name, "country": country, "lat": lat, "lon": lon, "period_start": start,
                 "date_used": start, "site_type": "Fortress/citadel"}  # fmt: skip
        asked = {FORT: context(FORT, **entry)}
        assert (asked[FORT]["region"], asked[FORT]["cutoff"]) == ("medieval Old World", 500)
        live = {FORT: live_row(**{k: v for k, v in entry.items() if k != "date_used"})}
        plan = build({FORT: decision_for("OUT_OF_WINDOW", found_start=start)}, live, asked)
        cells = {c.column: c.new_value for c in plan.changes}
        assert plan.skipped == [] and cells["scope_status"] == "retired"
        assert cells["scope_reason"] == f"E3: period_start {start} is past the cutoff; {FORT_TEXT}"

    def test_a_retirement_whose_re_check_precedes_the_web_answer_is_refused(self) -> None:
        """The wave takes only confirmed sites (`final_state`); a plan handed a confirmation that
        was answered before the web answer it stands for writes nothing."""
        again = {**decision_for("OUT_OF_WINDOW"), "answered_at": LATER_AT}
        with pytest.raises(MP.PlanError, match="answered before the web answer"):
            build({FORT: again}, {FORT: live_row()})
        kept = {**decision_for("PERIOD_WRONG"), "answered_at": LATER_AT}
        assert build({FORT: kept}, {FORT: live_row()}).sites == [FORT]

    def test_the_lane_refuses_retiring_a_d50_site(self) -> None:
        assert IL.scope_window_lane("2026-10-12").site_invariants == (L.D50_NOT_RETIRED,)

    def test_a_retirement_without_a_confirmation_is_refused(self) -> None:
        with pytest.raises(MP.PlanError, match="only after a CONFIRM"):
            build({FORT: decision_for("OUT_OF_WINDOW")}, {FORT: live_row()}, rechecks={})
        reject = {FORT: {**confirm(), "data": {**confirm()["data"], "verdict": "REJECT"}}}
        with pytest.raises(MP.PlanError, match="only after a CONFIRM"):
            build({FORT: decision_for("OUT_OF_WINDOW")}, {FORT: live_row()}, rechecks=reject)

    def test_the_plan_counts_the_transitions_and_writes_its_files_and_rollback(
        self, tmp_path: Path
    ) -> None:
        final = {FORT: decision_for("OUT_OF_WINDOW"), MUSEUM: decision_for("MUSEUM_KEEP", MUSEUM)}
        live = {
            FORT: live_row(),
            MUSEUM: live_row(MUSEUM, name="Museum", scope_status="pending", scope_reason="d"),
        }
        asked = {
            **ASKED,
            MUSEUM: context(
                MUSEUM,
                museum_question=True,
                name="Museum",
                scope_status="pending",
                scope_reason="d",
            ),
        }
        plan = SJ.build(final, {FORT: confirm()}, asked, live, "2026-10-12")
        mech = SJ.to_plan(plan, "2026-10-09T03:00:00+00:00")
        assert mech.counters == {
            "sites": 2, "cells": 4, "NULL->retired": 1, "pending->in_scope": 1,
            "skipped": 0, "period_wrong_handoffs": 0,
        }  # fmt: skip
        MP.write_plan_jsonl(mech, tmp_path / "PLAN.jsonl")
        MP.write_rollback_sql(mech, tmp_path / "ROLLBACK.sql", plan_path=tmp_path / "PLAN.jsonl")
        rollback = (tmp_path / "ROLLBACK.sql").read_text("utf-8")
        assert "2026-10-12_mechanical-scope-window-rollback" in rollback
        records = A.load_records(tmp_path / "PLAN.jsonl")
        A.validate_records(records, lane=plan.lane)

    def test_the_undo_of_a_wave_holds_only_while_the_stored_period_does(
        self, tmp_path: Path
    ) -> None:
        # the undo order of D20 (runbook WD2 1b): the reversal keeps the plan's premise, which
        # holds the stored start, so the period lane's step for a site of the wave is undone first
        plan = build({FORT: decision_for("PERIOD_WRONG")}, {FORT: live_row()})
        assert [r["site_id"] for r in plan.period_wrong] == [FORT]
        mech = SJ.to_plan(plan, "2026-10-09T03:00:00+00:00")
        MP.write_plan_jsonl(mech, tmp_path / "PLAN.jsonl")
        MP.write_rollback_sql(mech, tmp_path / "ROLLBACK.sql", plan_path=tmp_path / "PLAN.jsonl")
        rollback = (tmp_path / "ROLLBACK.sql").read_text("utf-8")
        assert "coalesce(u.period_start::text, 'NULL')" in rollback
        assert ") IS DISTINCT FROM p.premise" in rollback
        assert "no longer hold the premise the plan derived its value from" in rollback
        assert "| Pakistan | 1837 | NULL" in live_row()["premise"]
        assert live_row()["premise"] in rollback

    def test_a_wave_is_at_most_a_hundred_sites(self) -> None:
        plan = SJ.ScopePlan(SJ.scope_window_lane("2026-10-12"))
        for i in range(101):
            plan.changes.append(
                MP.Verdict(
                    f"{i:08d}-0000-4000-8000-000000000000",
                    "n",
                    True,
                    None,
                    "retired",
                    "r",
                    "",
                    "",
                    False,
                    "t",
                )
            )
        with pytest.raises(MP.PlanError, match="exceed one wave"):
            SJ.to_plan(plan, "t")

    def test_the_live_read_asks_the_lane_s_premise(self) -> None:
        sql = SJ.live_sql([FORT])
        assert "concat_ws(' | ', u.name" in sql and f"'{FORT}'::uuid" in sql
        assert sql.lstrip().upper().startswith("SELECT")
        assert "now()::text AS read_at" in sql, "the database's clock, as the export's exported_at"


class TestAnEntryThatMoved:
    """`export-moved`: a decided site the plan skipped because its entry changed is asked again on
    the entry as it is now."""

    def skip(self, sid: str = FORT, wave: str = "2026-10-12", reason: str = "entry-moved") -> dict:
        row = {"wave": wave, "site_id": sid, "name": "n", "reason": reason, "note": "x"}
        return {**row, "read_at": PLAN_READ_AT} if reason == "entry-moved" else row

    def now(self, sid: str = FORT, **over: Any) -> R.Question:
        """The site in a discovery read after the plan that skipped it."""
        return R.Question(sid, context(sid, **{"exported_at": READ_AFTER, **over}))

    def test_a_skipped_site_is_asked_on_its_entry_as_the_discovery_holds_it_now(self) -> None:
        fresh = {FORT: self.now(name="Ali Masjid"), MUSEUM: self.now(MUSEUM)}
        skips = [self.skip(), self.skip(MUSEUM, reason="gone"), self.skip(PENDING, reason="x")]
        questions, moved, left = SJ.moved_questions(skips, set(), fresh)
        assert [q.context["name"] for q in questions] == ["Ali Masjid"]
        assert moved == {FORT: "2026-10-12"} and left == []

    def test_a_site_already_asked_again_for_that_wave_is_not_asked_twice(self) -> None:
        fresh = {FORT: self.now(lat=34.5)}
        done = {(FORT, "2026-10-12")}
        assert SJ.moved_questions([self.skip()], done, fresh) == ([], {}, [])
        later = self.skip(wave="2026-10-13")
        questions, moved, _ = SJ.moved_questions([self.skip(), later], done, fresh)
        assert len(questions) == 1 and moved == {FORT: "2026-10-13"}

    def test_a_site_that_left_the_population_is_listed_and_not_asked(self) -> None:
        got = SJ.moved_questions([self.skip()], set(), {})
        assert got == ([], {}, [FORT])

    @pytest.mark.parametrize("read", [ASKED_FROM, "2026-10-12 07:59:59+00", PLAN_READ_AT])
    def test_a_discovery_not_read_after_the_plan_that_found_the_move_is_refused(
        self, read: str
    ) -> None:
        """The plan found the move when it read production (the skip's `read_at`). The discovery
        the site was asked from, one built between the question and that plan and one read in the
        plan's own instant cannot show the entry the plan found, whatever they hold."""
        for over in ({}, {"name": "Ali Masjid"}):
            fresh = {FORT: self.now(exported_at=read, **over)}
            with pytest.raises(common.IdentityError, match="build the discovery again first"):
                SJ.moved_questions([self.skip()], set(), fresh)

    def test_a_site_whose_move_was_undone_is_asked_again_and_blocks_no_other(self) -> None:
        """A discovery read after the plan holds FORT as it was asked (the write that moved it was
        rolled back) and MUSEUM renamed. That is no stale discovery: both are asked, FORT on the
        entry it has again, because only an imported moved round opens it for a new wave."""
        fresh = {FORT: self.now(), MUSEUM: self.now(MUSEUM, name="Museum of Peshawar")}
        assert all(fresh[FORT].context[k] == context(FORT)[k] for k in SJ.JUDGED)
        skips = [self.skip(), self.skip(MUSEUM)]
        questions, moved, left = SJ.moved_questions(skips, set(), fresh)
        assert [q.site_id for q in questions] == [FORT, MUSEUM]
        assert moved == {FORT: "2026-10-12", MUSEUM: "2026-10-12"} and left == []


TS_OTHER = MUSEUM


def test_a_re_check_answer_names_this_question_s_site() -> None:
    raw = {
        "site_id": TS_OTHER,
        "verdict": "CONFIRM",
        "why": "read",
        "quotes": [q(FORT_PAGE, FORT_TEXT)],
    }
    with pytest.raises(R.AnswerError, match="is not this question's"):
        SJ.parse_recheck(json.dumps(raw), {"site_id": FORT})
