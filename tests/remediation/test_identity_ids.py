"""The ids lane: which item and article is this very site - the question, its gates, the agreement of two
independent readers, the link step and the lists the other lanes read.

DB-less and offline: the leads come from fake Wikidata reads, every cited page is stored beforehand,
the live read is a fake reader that answers by the statement it is sent.
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _p in (REPO, REPO / "scripts" / "remediation", REPO / "output" / "remediation" / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import qid_repair as QR  # noqa: E402
from identity import common, waves  # noqa: E402
from identity import ids as I  # noqa: E402
from identity import ids_plan as P  # noqa: E402
from identity import retarget_plan as RP  # noqa: E402
from identity import rounds as R  # noqa: E402
from identity import run as RUN  # noqa: E402
from identity.findings import Finding, read_findings  # noqa: E402
from opus_audit import quotes as Q  # noqa: E402

from tests.remediation.identity_b_fixtures import (  # noqa: E402
    ENT,
    WP,
    answer_all,
    entity,
    html,
    resolution,
    store,
)
from tests.remediation.identity_fixtures import export_of, ext, site  # noqa: E402

A1 = "a1000000-0000-4000-8000-000000000001"
B1 = "b1000000-0000-4000-8000-000000000001"
C1 = "c1000000-0000-4000-8000-000000000001"
LAT, LON = 36.34, 30.17
MUSEUM = "https://museum.example/limyra"
MUSEUM_TEXT = "Limyra lies in Lycia near Finike."
ARTICLE_TEXT = "Limyra was a small city in ancient Lycia."
#: After D159 put both roles on the model that answers now.
ANSWERED = "2026-12-22T02:00:00+00:00"
#: The write's time in the journal, as Postgres prints it; the review came before the answers.
WRITTEN = "2026-12-22 05:00:00.25+00"
REVIEWED = "2026-12-22T01:00:00+00:00"
REVIEWED_AGAIN = "2026-12-22T08:00:00+00:00"


def q(url: str, quote: str) -> dict[str, str]:
    return {"url": url, "quote": quote}


def row(sid: str = A1, **over: Any) -> dict[str, Any]:
    place = {"lat": LAT, "lon": LON, "country": "Turkey"}
    return site(id=sid, **{"name": "Limyra Antik Kenti", **place, **over})


def context(sid: str = A1, **over: Any) -> dict[str, Any]:
    leads = [
        {"qid": "Q700", "label": "Limyra", "description": "ancient city", "metres": 120,
         "enwiki": "Limyra", "found_by": [I.AROUND]},
    ]  # fmt: skip
    ctx = I.context(row(sid), ["the record carries no Wikidata item"], {}, ["Limyra"], leads,
                    {"Q700": [{"site_id": B1, "name": "Other Limyra"}]}, [], "2026-12-21 21:41:09+00")  # fmt: skip
    return {**ctx, **over}


def item(sid: str = A1, **over: Any) -> dict[str, Any]:
    return {
        "site_id": sid, "verdict": "ITEM", "qid": "Q700", "enwiki_title": "Limyra",
        "source_url": None, "stored_about": None, "why": "Its item and its article are about the ancient city.",
        "quotes": [q(ENT.format("Q700"), '"value": "Limyra"'), q(WP + "Limyra", ARTICLE_TEXT)], **over,
    }  # fmt: skip


def none(sid: str = A1, **over: Any) -> dict[str, Any]:
    return {
        "site_id": sid, "verdict": "NONE", "qid": None, "enwiki_title": None, "source_url": None,
        "stored_about": None, "why": "Searched Wikidata and tr.wikipedia; only the modern village has an item.",
        "quotes": [q(MUSEUM, MUSEUM_TEXT)], **over,
    }  # fmt: skip


#: A record that carries another thing's links, and the answer's words and quotes on them.
GENERIC = {"qids": ["Q1"], "enwiki": ["Taula"], "source_url": WP + "Taula"}
ABOUT = {"stored_about": "Both are about a kind of monument."}
LOST = [q(ENT.format("Q1"), "T-shaped monument"), q(WP + "Taula", "A taula is a kind of monument.")]


def drop(data: dict[str, Any], **over: Any) -> dict[str, Any]:
    """The answer on a `GENERIC` record: it gives up both links and quotes what they are about."""
    return {**data, **ABOUT, "quotes": [*data["quotes"], *LOST], **over}


def parse(data: dict[str, Any], ctx: dict[str, Any] | None = None) -> I.Answer:
    return I.parse(json.dumps(data), ctx or context())


TITLES = {"Limyra": resolution("Q700", LAT, LON, canonical_title="Limyra")}


def item_page(lat: float | None = LAT, lon: float | None = LON, **sitelink: Any) -> bytes:
    body = json.loads(entity("Q700", "Limyra", lat, lon))
    if sitelink:
        body["entities"]["Q700"]["sitelinks"] = {"enwiki": sitelink}
    return json.dumps(body).encode()


def seed(pages: Path, page: bytes | None = None) -> None:
    store(
        pages, ENT.format("Q700"), page or item_page(title="Limyra", badges=[]),
        content_type="application/json",
    )  # fmt: skip
    store(pages, WP + "Limyra", html(ARTICLE_TEXT))
    store(pages, MUSEUM, html(MUSEUM_TEXT))


def decide(tmp_path: Path, data: dict[str, Any], page: bytes | None = None,
           ctx: dict[str, Any] | None = None, titles: Any = None) -> R.Outcome:  # fmt: skip
    seed(tmp_path / "pages", page)
    env = R.Env(Q.Library(REPO, tmp_path / "pages"), titles or TITLES)
    ctx = ctx or context()
    return I.decide(I.parse(json.dumps(data), ctx), ctx, env)


def review_row(sid: str, part: str, at: str = REVIEWED) -> dict[str, Any]:
    """A row of `site_review/run.py findings --aspect identity --out FILE`."""
    entry = {"status": "wrong", "part": part, "quote": "q", "detail": "d"}
    return {"site_id": sid, "name": "n", "round": 1, "at": at, "aspect": "identity",
            "status": "wrong", "coherent": None, "detail": "d", "findings": [entry]}  # fmt: skip


# ------------------------------------------------------------------------------ the population
class TestThePopulation:
    def exported(self):
        return export_of(
            [row(A1), row(B1, name="Taula"), row(C1, name="Oddendale")],
            ext_ids=[
                ext(B1, "wikidata_qid", "Q1"), ext(B1, "enwiki_title", "Taula"),
                ext(C1, "wikidata_qid", "Q2"), ext(C1, "enwiki_title", "Oddendale"),
            ],
        )  # fmt: skip

    def test_a_site_without_an_item_and_one_with_a_generic_article_are_asked(self) -> None:
        got = I.population(self.exported(), [])
        assert list(got) == [A1, B1]
        assert "no Wikidata item" in got[A1][0] and "a kind of thing" in got[B1][0]

    def test_a_wrong_link_of_the_duplicate_question_is_asked_while_the_site_is_shown(self) -> None:
        wrong = [
            {"wrong_id": [{"site_id": C1, "why": "the hamlet"}, {"site_id": "gone", "why": "w"}]}
        ]
        got = I.population(self.exported(), wrong)
        assert set(got) == {A1, B1, C1} and "the hamlet" in got[C1][0]

    def test_a_flagged_site_is_asked_and_an_unknown_one_refused(self) -> None:
        got = I.population(self.exported(), [], {C1: Finding(REVIEWED, "article")})
        assert "found its English Wikipedia article wrong or unclear" in got[C1][0]
        with pytest.raises(common.IdentityError, match="1 flagged"):
            I.population(self.exported(), [], {"gone": Finding(REVIEWED, "item")})

    @pytest.mark.parametrize("part", ["picture", "card", "description"])
    def test_a_finding_about_another_part_is_another_lane_s(self, part: str) -> None:
        assert C1 not in I.population(self.exported(), [], {C1: Finding(REVIEWED, part)})

    def test_the_findings_are_read_with_their_part_and_time(self, tmp_path: Path) -> None:
        path = tmp_path / "f.jsonl"
        common.write_jsonl(path, [review_row(A1, "article")])
        assert read_findings(path, "identity") == {
            A1: Finding(REVIEWED, "article", "wrong", "d", "q")
        }
        assert read_findings(None, "identity") == {}
        with pytest.raises(common.IdentityError, match="make it with --aspect name"):
            read_findings(path, "name")

    def test_the_questions_need_the_leads_of_every_site(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(I.export, "load_export", lambda path: self.exported())
        cache = tmp_path / "cache"
        cache.mkdir()
        (cache / "INDEX.jsonl").write_text("", encoding="utf-8")
        monkeypatch.setattr(I, "wiki_cache_dir", lambda root=None: cache)
        common.write_jsonl(tmp_path / "DUP_DECISIONS.jsonl", [])
        with pytest.raises(common.IdentityError, match="candidates` first"):
            I.web_questions(tmp_path)
        leads = tmp_path / I.LANE / I.CANDIDATES_FILE
        shown = {r["id"]: r for r in I.load_population(tmp_path, {})[0].shown}
        lines = [
            {"site_id": s, "candidates": [], "searched_as": I.searched_as(shown[s])}
            for s in (A1, B1)
        ]
        common.write_jsonl(leads, lines[:1])
        with pytest.raises(common.IdentityError, match="1 site.s. have no leads"):
            I.web_questions(tmp_path)
        elsewhere = {**lines[1], "searched_as": {**lines[1]["searched_as"], "name": "The town"}}
        common.write_jsonl(leads, [lines[0], elsewhere])  # its leads are the old name's
        with pytest.raises(common.IdentityError, match="1 site.s. have no leads"):
            I.web_questions(tmp_path)
        common.write_jsonl(leads, [lines[0], elsewhere, lines[1]])
        assert [x.site_id for x in I.web_questions(tmp_path)] == [A1, B1]


# ------------------------------------------------------------------------------ the leads
def facts(label: str, lat: float | None, *, enwiki: str | None = None) -> dict[str, Any]:
    return {
        "names": {"labels": {"tr": label}, "aliases": {}, "sitelinks": {}, "missing": False},
        "claims": {"missing": False, "enwiki": enwiki,
                   "p625": None if lat is None else {"lat": lat, "lon": LON}},
        "description": None,
    }  # fmt: skip


class TestTheLeads:
    def test_the_own_page_comes_first_then_a_like_name_then_the_nearest(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        known = {
            "Q1": facts("Bus stop", LAT), "Q2": facts("Limyra tiyatrosu", LAT + 0.002),
            "Q3": facts("Zemuri", LAT + 0.004), "Q4": facts("Limyra elsewhere", LAT + 1.0),
        }  # fmt: skip
        monkeypatch.setattr(I.QRS, "neighbours", lambda net, lat, lon: ["Q1", "Q2"])
        monkeypatch.setattr(I.QRS, "search", lambda net, name: ["Q4", "Q2"])
        monkeypatch.setattr(I.QRS, "entities", lambda net, qids: {x: known[x] for x in qids})
        monkeypatch.setattr(
            I.H, "resolve_wiki_titles",
            lambda net, lang, titles: {titles[0]: {"wikibase_item": "Q3"}},
        )  # fmt: skip
        slept: list[float] = []
        mine = row(source_url="https://tr.wikipedia.org/wiki/Limyra")
        got = I.read_leads(None, mine, sleep=slept.append)  # type: ignore[arg-type]
        assert [c["qid"] for c in got] == ["Q3", "Q2", "Q1"], "one a degree away is no lead"
        assert got[1]["found_by"] == [I.AROUND, I.BY_NAME] and got[1]["metres"] == 222
        assert len(slept) == 4, "one pause after every request"

    def test_an_interrupted_run_goes_on_where_it_stopped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        asked: list[str] = []
        monkeypatch.setattr(I, "read_leads", lambda net, r, sleep: asked.append(r["id"]) or [])
        path = tmp_path / "ids" / I.CANDIDATES_FILE
        rows = [row(A1), row(B1)]
        first = I.collect_candidates(path, None, rows[:1], now=lambda: "t")  # type: ignore[arg-type]
        assert first == {"sites": 1, "read": 1, "known": 0, "without_a_lead": 1}
        assert I.collect_candidates(path, None, rows, now=lambda: "t")["read"] == 1  # type: ignore[arg-type]
        assert asked == [A1, B1] and len(common.read_jsonl(path)) == 2

    def test_a_record_another_lane_moved_is_looked_up_again(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """D13 gives a record its ancient site's name and point: the leads around the town are stale."""
        monkeypatch.setattr(I, "read_leads", lambda net, r, sleep: [{"qid": r["name"]}])
        path = tmp_path / "ids" / I.CANDIDATES_FILE
        rows = [row(A1), row(B1)]
        I.collect_candidates(path, None, rows, now=lambda: "t")  # type: ignore[arg-type]
        for change in ({"name": "Kydonia"}, {"name": "Kydonia", "lat": rows[0]["lat"] + 0.01}):
            moved = [{**rows[0], **change}, rows[1]]
            for read in (1, 0):  # read once more, and then known as it is now
                got = I.collect_candidates(path, None, moved, now=lambda: "t")  # type: ignore[arg-type]
                assert got["read"] == read
        last = {r["site_id"]: r["candidates"] for r in common.read_jsonl(path)}
        assert last[A1] == [{"qid": "Kydonia"}] and len(common.read_jsonl(path)) == 4


# ------------------------------------------------------------------------------ the question
class TestTheQuestion:
    def test_the_prompt_shows_the_record_the_leads_and_who_carries_them(self) -> None:
        text = I.render(context())
        assert "name:         Limyra Antik Kenti" in text and "other names:  Limyra" in text
        assert "Q700 Limyra: ancient city; 120 m from the point" in text
        assert f"already the item of another record of the map: Other Limyra ({B1})" in text
        assert "the record carries no Wikidata item" in text
        assert "EARLIER ANSWER" not in text
        assert "AN EARLIER ANSWER" in I.render(context(), "qid: not proven")

    def test_the_second_reader_is_asked_the_same_question_and_told_of_no_answer(self) -> None:
        web = {A1: {"site_id": A1, "status": R.DECIDED, "data": none()}}
        asked = [R.Question(A1, context()), R.Question(B1, context(B1))]
        assert I.confirm_questions(asked, web) == [asked[0]]

    def test_the_two_open_stages_and_the_settling_one_have_their_roles(self) -> None:
        got = {s: I.spec(s).role for s in (I.WEB, I.CONFIRM, I.SETTLE)}
        assert got == {
            "ids-web": "web_verifier", "ids-confirm": "adversarial", "ids-settle": "adversarial",
        }  # fmt: skip


# ------------------------------------------------------------------------------ the answer
class TestTheAnswer:
    def test_an_item_with_and_without_an_article_and_a_none_parse(self) -> None:
        assert parse(item()).enwiki_title == "Limyra"
        assert parse(item(enwiki_title=None)).enwiki_title is None
        assert parse(none()).qid is None
        assert I.titles(parse(none()), context()) == set()

    @pytest.mark.parametrize(
        ("data", "problem"),
        [
            (item(verdict="MAYBE"), "is not one of ITEM, UNPLACED, NONE"),
            (item(site_id=B1), "is not this question's"),
            (item(qid="Limyra"), "not a Wikidata item id"),
            (item(qid="Q701"), "a quote cites"),
            (item(quotes=[q(ENT.format("Q700"), "Limyra")]), "enwiki_title: a quote cites"),
            (item(enwiki_title="Limyra#History"), "is not an article title"),
            (none(qid="Q700"), "null for NONE"),
            (none(quotes=[]), "at least 1 quote"),
            (none(quotes=[q(ENT.format("Q1"), "x")]), "other than Wikidata"),
            (none(source_url="https://museum.example/other"), "a quote cites the page given"),
            (none(source_url=WP + "Limyra"), "only ever the article given"),
            (none(source_url="http://en.wikipedia.org/wiki/Limyra"), "only ever the article"),
            (none(source_url="https://en.m.wikipedia.org/wiki/Limyra"), "only ever the article"),
            (none(source_url="https://en.wikipedia.org/w/index.php?title=X"), "only ever the art"),
            (item(source_url="https://en.m.wikipedia.org/wiki/Limyra"), "only ever the article"),
            (none(**ABOUT), "null when no current item or article is given up"),
            (none(source_url=ENT.format("Q1")), "no page about the site"),
            (none(quotes=[q(MUSEUM, " Limyra ")]), "one quote has at least 8 characters"),
        ],
    )
    def test_the_rules_an_answer_can_break_on_its_own(
        self, data: dict[str, Any], problem: str
    ) -> None:
        with pytest.raises(R.AnswerError, match=problem):
            parse(data)


class TestAStoredLink:
    """An answer that gives up a link the record carries shows what that link is about."""

    @pytest.mark.parametrize(
        ("data", "problem"),
        [
            (none(), "the answer gives up .*Q1.json, .*Taula: say what each is about"),
            (
                drop(none(), quotes=none()["quotes"]),
                "stored_about: a quote cites .*Q1.json, .*Taula",
            ),
            (drop(none(), quotes=[*none()["quotes"], LOST[0]]), "a quote cites .*wiki/Taula$"),
            (drop(item(), quotes=[*item()["quotes"], LOST[1]]), "a quote cites .*Q1.json$"),
            (drop(none(), quotes=LOST), "a NONE quotes a page that describes the site"),
        ],
    )
    def test_a_link_is_not_given_up_unread(self, data: dict[str, Any], problem: str) -> None:
        with pytest.raises(R.AnswerError, match=problem):
            parse(data, context(**GENERIC))

    def test_the_article_behind_the_source_url_is_a_stored_link_too(self) -> None:
        with pytest.raises(R.AnswerError, match="gives up .*wiki/Taula"):
            parse(none(), context(source_url=WP + "Taula"))

    def test_an_answer_that_quotes_them_parses_and_one_that_keeps_them_says_nothing(self) -> None:
        assert parse(drop(none()), context(**GENERIC)).stored_about == ABOUT["stored_about"]
        kept = context(qids=["Q700"], enwiki=["Limyra"], source_url=WP + "Limyra")
        assert parse(item(), kept).stored_about is None

    def test_the_question_asks_about_a_given_up_link_just_what_the_parser_takes(self) -> None:
        """UNPLACED is never written, so it gives nothing up; an address that only redirects to the
        article given is no other subject, and is quoted at the address the record carries."""
        with pytest.raises(R.AnswerError, match="stored_about is null"):
            parse(drop(item(verdict="UNPLACED")), context(**GENERIC))
        assert parse(item(verdict="UNPLACED"), context(**GENERIC)).stored_about is None
        moved = context(source_url=WP + "Limyra_(Lycia)")
        there = item(stored_about="redirect to Limyra")
        there["quotes"] = [*there["quotes"], q(WP + "Limyra_(Lycia)", ARTICLE_TEXT)]
        assert parse(there, moved).stored_about == "redirect to Limyra"
        (rule,) = [x for x in I.render(moved).split("\n") if x.startswith("6. stored_about")]
        assert "an ITEM or a NONE" in rule and "UNPLACED gives nothing up" in rule
        assert '"redirect to <Title>"' in rule

    def test_a_spanish_or_an_other_page_may_be_the_source(self) -> None:
        page = "https://es.wikipedia.org/wiki/Limira"
        data = none(source_url=page, quotes=[q(page, "Limira es una ciudad antigua")])
        assert parse(data).source_url == page


class TestTheGates:
    def test_an_item_at_the_point_with_its_own_article_is_decided(self, tmp_path: Path) -> None:
        got = decide(tmp_path, item())
        assert got.status == R.DECIDED, got.reason
        assert "P625 0 m from the stored point" in got.data["facts"]["note"]

    def test_an_item_more_than_a_kilometre_away_or_without_a_point_is_held(
        self, tmp_path: Path
    ) -> None:
        far = decide(tmp_path / "far", item(enwiki_title=None, quotes=item()["quotes"][:1]),
                     item_page(LAT + 0.02))  # fmt: skip
        assert far.status == R.HELD and "not proven at the site's place (P625 22" in far.reason
        bare = decide(tmp_path / "bare", item(), item_page(None, None),
                      titles={"Limyra": resolution("Q700", canonical_title="Limyra")})  # fmt: skip
        assert bare.status == R.HELD and "no coordinates" in bare.reason

    def test_the_article_s_point_places_an_item_without_one(self, tmp_path: Path) -> None:
        got = decide(tmp_path, item(), item_page(None, None))
        assert got.status == R.DECIDED and "the article 0 m" in got.data["facts"]["note"]

    def test_an_article_of_another_item_is_held(self, tmp_path: Path) -> None:
        titles = {"Limyra": resolution("Q9", LAT, LON, canonical_title="Limyra")}
        got = decide(tmp_path, item(), titles=titles)
        assert got.status == R.HELD and "is the item Q9" in got.reason

    def test_an_item_with_an_article_the_answer_left_out_is_held(self, tmp_path: Path) -> None:
        alone = item(enwiki_title=None, quotes=item()["quotes"][:1])
        got = decide(tmp_path / "a", alone)
        assert got.status == R.HELD and "the English article of Q700 is 'Limyra'" in got.reason
        redirect = item_page(title="Lycia", badges=["Q70893996"])
        assert decide(tmp_path / "b", alone, redirect).status == R.DECIDED
        assert decide(tmp_path / "c", alone, item_page()).status == R.DECIDED

    def test_a_quote_the_page_does_not_hold_is_held(self, tmp_path: Path) -> None:
        got = decide(tmp_path, none(quotes=[q(MUSEUM, "Limyra lies in Caria.")]))
        assert got.status == R.HELD and got.reason.startswith("quotes:")

    @pytest.mark.parametrize("metres", [None, 2224])
    def test_the_right_item_that_cannot_be_placed_is_an_answer_of_its_own(
        self, tmp_path: Path, metres: int | None
    ) -> None:
        """The record's own right item, without coordinates and over 1 km away: `NONE` would delete it."""
        page = item_page(None, None) if metres is None else item_page(LAT + 0.02)
        bare = {"Limyra": resolution("Q700", canonical_title="Limyra")}
        stored = context(qids=["Q700"], enwiki=["Limyra"], source_url=WP + "Limyra")
        held = decide(tmp_path, item(), page, ctx=stored, titles=bare)
        assert held.status == R.HELD and "the answer is UNPLACED, never NONE" in held.reason
        with pytest.raises(R.AnswerError, match="gives up .*Q700.json"):
            parse(none(), stored)
        got = decide(tmp_path, item(verdict="UNPLACED"), page, ctx=stored, titles=bare)
        assert got.status == R.DECIDED, got.reason
        assert got.data["facts"]["note"].endswith(
            "no coordinates" if metres is None else f"P625 {metres} m from the stored point"
        )

    def test_an_item_at_the_place_is_not_unplaced(self, tmp_path: Path) -> None:
        got = decide(tmp_path, item(verdict="UNPLACED"))
        assert got.status == R.HELD and "lies at the site's place" in got.reason

    def test_the_question_never_sends_an_item_without_coordinates_to_none(self) -> None:
        text = I.render(context())
        assert "Never answer NONE because an item cannot be placed" in text
        assert "cannot be used" not in text


# ------------------------------------------------------------------------------ the agreement
def decision(
    data: dict[str, Any], status: str = R.DECIDED, at: str = ANSWERED, **over: Any
) -> dict[str, Any]:
    quotes = [{**x, "outcome": "found", "detail": ""} for x in data["quotes"]]
    facts_ = {"label": "Limyra", "note": "Q700: P625 0 m", "article": ""} if data["qid"] else None
    return {
        "site_id": data["site_id"], "status": status, "reason": "why", "round": "r1",
        "answered_by": "web_verifier:r1-b01", "answered_at": at,
        "data": {"facts": facts_, **data, "quotes": quotes, **over},
    }  # fmt: skip


class TestTheAgreement:
    def state(
        self, first: Any, second: Any = None, third: Any = None, exported: Any = None
    ) -> dict[str, Any]:
        pack = lambda d: {} if d is None else {A1: d}  # noqa: E731
        (got,) = I.final_state(
            {A1: first}, pack(second), pack(third), exported or export_of([row(A1)])
        )
        return got

    def test_two_readers_that_name_the_same_thing_settle_it(self) -> None:
        got = self.state(decision(item()), decision(item()))
        assert got["state"] == "item" and len(got["agreed"]) == 2
        assert self.state(decision(none()), decision(none()))["state"] == "none"

    def test_one_reader_alone_settles_nothing(self) -> None:
        assert self.state(decision(none()))["state"] == "waiting"
        assert self.state(decision(none(), R.HELD))["state"] == "held"
        got = self.state(decision(none()), decision(none(), R.HELD))
        assert got["state"] == "held" and got["reason"] == "ids-confirm: why"

    def test_the_review_and_one_later_answer_that_gives_the_link_up_settle_it(self) -> None:
        stored = {A1: context(qids=["Q9"], enwiki=["T"])}
        before, after = REVIEWED, "2027-01-01T00:00:00+00:00"
        assert before < ANSWERED < after

        def settled(first: Any, part: str = "item", status: str = "wrong", at: str = before) -> Any:
            found = {A1: Finding(at, part, status, "the living town", "is a town")}
            return I.settled_by_review({A1: first}, stored, found)

        given_up = settled(decision(none()))
        assert list(given_up) == [A1]
        exported = export_of([row(A1)])
        (got,) = I.final_state({A1: decision(none())}, {}, {}, exported, given_up)
        assert got["state"] == "none" and len(got["agreed"]) == 1 and got["review"].part == "item"
        lines = P._evidence(got, "wikidata_qid", None)
        assert "the site review and an independent reader find" in lines[0]
        assert any(line.endswith('item wrong: the living town - "is a town"') for line in lines)
        asked = [R.Question(A1, stored[A1])]
        assert I.confirm_questions(asked, {A1: decision(none())}, given_up) == []
        # a second reader who was asked counts as before
        second = {A1: decision(item())}
        (both,) = I.final_state({A1: decision(none())}, second, {}, exported, given_up)
        assert both["review"] is None and both["reason"] == "ids-settle is not answered yet"

        keeps = decision(item(qid="Q9"))
        assert settled(keeps) == {}, "the answer keeps what the review calls wrong"
        assert list(settled(keeps, status="unclear")) == [A1]
        assert settled(decision(item()), part="article", at=after) == {}, "older than the finding"
        assert settled(decision(none(), R.HELD)) == {} and settled(None) == {}
        assert settled(decision(none()), part="description") == {}

    def test_a_third_reader_decides_between_two_and_a_third_opinion_disputes(self) -> None:
        first, second = decision(item()), decision(none())
        assert self.state(first, second)["reason"] == "ids-settle is not answered yet"
        got = self.state(first, second, decision(none()))
        assert got["state"] == "none" and got["agreed"][0] is second and got["dissent"] is first
        assert self.state(first, second, decision(item()))["agreed"][0] is first
        other = decision(item(qid="Q701"))
        assert self.state(first, second, other)["state"] == "disputed"

    def test_two_readers_of_one_item_and_two_articles_differ(self) -> None:
        got = self.state(decision(item()), decision(item(enwiki_title=None)))
        assert got["reason"] == "ids-settle is not answered yet"

    def test_a_right_item_that_cannot_be_placed_stays_open(self) -> None:
        got = self.state(*[decision(item(verdict="UNPLACED"))] * 2)
        assert got["state"] == "unplaced" and P.writable([got], {A1: context()}) == {}

    def test_an_unplaced_item_the_orchestrator_places_is_written_with_the_hand_named(self) -> None:
        data = item(verdict="UNPLACED", enwiki_title=None)
        page = data["quotes"][0]["url"]
        by_hand = {"site_id": A1, "item": "Q700", "source_url": page, "why": "The item is the ruin.",
                   "by": "orchestrator", "at": ANSWERED}  # fmt: skip
        both = [{A1: decision(data)}] * 2
        ask = lambda hand: I.final_state(*both, {}, export_of([row(A1)]), None, {A1: hand})[0]  # noqa: E731
        got = ask(by_hand)
        assert got["state"] == "item" and got["placed"] == by_hand
        links = (("wikidata_qid", "Q1"), ("enwiki_title", "Taula"))
        plan = P.build_links(
            {A1: got},
            {A1: context(**GENERIC)},
            live(live_row(links=links, source_url=WP + "Taula")),
        )
        assert {c.kind: c.new_value for c in plan.links} == {
            "wikidata_qid": "Q700", "enwiki_title": None, "source_url": page,
        }  # fmt: skip
        assert all(any("placed by hand, orchestrator" in e for e in c.evidence) for c in plan.links)
        with pytest.raises(ValueError, match="the answer names another"):
            ask({**by_hand, "item": "Q701"})
        with pytest.raises(ValueError, match="not a page the answer quotes"):
            ask({**by_hand, "source_url": MUSEUM})
        shown = export_of([row(A1), row(B1)], ext_ids=[ext(B1, "wikidata_qid", "Q700")])
        assert I.final_state(*both, {}, shown, None, {A1: by_hand})[0]["state"] == "duplicate"
        decided = [{A1: decision(item())}] * 2
        assert (
            I.final_state(*decided, {}, export_of([row(A1)]), None, {A1: by_hand})[0]["placed"]
            is None
        )

    def test_an_item_another_record_carries_is_a_duplicate_while_the_export_shows_it(self) -> None:
        both = [decision(item())] * 2
        shown = [row(A1), row(B1, name="Other")]
        carried = export_of(shown, ext_ids=[ext(B1, "wikidata_qid", "Q700")])
        got = self.state(*both, exported=carried)
        assert got["state"] == "duplicate" and f"Other ({B1})" in got["reason"]
        assert self.state(*both, exported=export_of(shown))["state"] == "item", "D14 has decided"
        mine = export_of(shown, ext_ids=[ext(A1, "wikidata_qid", "Q700")])
        assert self.state(*both, exported=mine)["state"] == "item"

    def test_one_item_for_two_asked_sites_is_a_duplicate_until_one_leaves(self) -> None:
        web = {s: decision(item(s)) for s in (A1, B1)}
        both = export_of([row(A1), row(B1)])
        assert [r["state"] for r in I.final_state(web, web, {}, both)] == ["duplicate"] * 2
        assert I.final_state(web, web, {}, export_of([row(A1)]))[0]["state"] == "item"

    def test_a_disagreement_is_settled_by_a_third_blind_reader(self) -> None:
        asked = [R.Question(s, context(s)) for s in (A1, B1)]
        web = {A1: decision(item()), B1: decision(none(B1))}
        confirm = {A1: decision(none()), B1: decision(none(B1))}
        assert I.settle_questions(asked, web, confirm) == [asked[0]]

    def test_an_answer_older_than_the_one_it_confirms_stands_for_nothing(self) -> None:
        web = decision(item(), at="2026-12-23T02:00:00+00:00")
        got = self.state(web, decision(item()), decision(item()))
        assert got["state"] == "waiting" and got["reason"] == "ids-confirm is not answered yet"
        asked = [R.Question(A1, context())]
        assert I.settle_questions(asked, {A1: web}, {A1: decision(none())}) == []


# ------------------------------------------------------------------------------ the plan
def live_row(sid: str = A1, links: tuple[tuple[str, str], ...] = (), **over: Any) -> dict[str, Any]:
    return {
        "site_id": sid, "source_id": "ancient_nerds", "name": "Limyra Antik Kenti",
        "source_url": None, "scope_status": None,
        "ext": [{"kind": k, "value": v} for k, v in links], **over,
    }  # fmt: skip


def live(*rows: dict[str, Any], holders: dict[str, Any] | None = None) -> RP.Live:
    return RP.Live({r["site_id"]: r for r in rows}, holders or {}, {}, {}, {})


def final(data: dict[str, Any], sid: str = A1) -> dict[str, Any]:
    state = "none" if data["verdict"] == "NONE" else "item"
    return {"site_id": sid, "state": state, "reason": "", "agreed": [decision(data)] * 2,
            "dissent": None, "review": None, "placed": None, "answered_at": ANSWERED}  # fmt: skip


class TestThePlan:
    def test_a_first_link_is_an_insert_that_leaves_another_source_alone(self) -> None:
        ctx = context(source_url=MUSEUM)
        plan = P.build_links({A1: final(item())}, {A1: ctx}, live(live_row(source_url=MUSEUM)))
        assert [(c.table, c.kind, c.old_value, c.new_value) for c in plan.links] == [
            (QR.TABLE, "wikidata_qid", None, "Q700"),
            (QR.TABLE, "enwiki_title", None, "Limyra"),
        ]
        assert plan.skipped == [] and len({c.change_key for c in plan.links}) == 2
        assert any("P625 0 m" in e for e in plan.links[0].evidence)

    def test_a_wrong_link_is_replaced_with_its_article_url(self) -> None:
        stored = live_row(links=(("wikidata_qid", "Q1"), ("enwiki_title", "Taula")),
                          source_url=WP + "Taula")  # fmt: skip
        plan = P.build_links({A1: final(item())}, {A1: context(**GENERIC)}, live(stored))
        assert {c.kind: (c.old_value, c.new_value) for c in plan.links} == {
            "wikidata_qid": ("Q1", "Q700"), "enwiki_title": ("Taula", "Limyra"),
            "source_url": (WP + "Taula", WP + "Limyra"),
        }  # fmt: skip

    def test_a_wrong_link_nothing_replaces_is_removed_and_its_url_replaced_or_cleared(self) -> None:
        ctx = context(**GENERIC)
        named = decision(drop(none(), source_url=MUSEUM))
        assert P.target(ctx, [named, named]) == {
            "wikidata_qid": None, "enwiki_title": None, "source_url": MUSEUM,
        }  # fmt: skip
        cells = P.cells(ctx, P.target(ctx, [decision(none())] * 2))
        assert cells == [
            ("wikidata_qid", "Q1", None), ("enwiki_title", "Taula", None),
            ("source_url", WP + "Taula", None),
        ]  # fmt: skip

    def test_a_page_only_one_reader_names_is_not_written(self) -> None:
        """`source_url` reaches production on two answers like the other values, or not at all."""
        ctx, other = context(**GENERIC), "https://register.example/limyra"
        for urls in ((None, MUSEUM), (MUSEUM, None), (MUSEUM, other)):
            pair = [decision(drop(none(), source_url=u)) for u in urls]
            assert P.target(ctx, pair)["source_url"] is None, urls
            got = {**final(none()), "agreed": pair}
            stored = live_row(links=(("wikidata_qid", "Q1"), ("enwiki_title", "Taula")),
                              source_url=WP + "Taula")  # fmt: skip
            plan = P.build_links({A1: got}, {A1: ctx}, live(stored))
            url = next(c for c in plan.links if c.kind == "source_url")
            assert url.new_value is None and "was not agreed on" in url.evidence[0]
            (result,) = P.result_rows([got], {A1: ctx}, {}, {}, "R")
            assert result["sources_named"] == sorted({u for u in urls if u})

    def test_the_evidence_says_who_stands_behind_each_value(self) -> None:
        ctx = context(**GENERIC)
        both = {**final(none()), "agreed": [decision(drop(none(), source_url=MUSEUM))] * 2}
        assert (
            "two independent readers give up the stored article and name this page"
            in (P._evidence(both, "source_url", MUSEUM)[0])
        )
        lines = P._evidence(both, "wikidata_qid", None)
        assert "find the stored link to be about something else" in lines[0]
        assert f"the stored links: {ABOUT['stored_about']}" in lines
        settled = {**both, "dissent": decision(item())}
        lines = P._evidence(settled, "enwiki_title", None)
        assert "two of three independent readers" in lines[0]
        assert lines[-1].startswith("the third reader answered otherwise: ") and "Q700" in lines[-1]
        assert P._evidence(final(item()), "source_url", WP + "Limyra")[0].endswith(
            "the article two independent readers name"
        )
        assert P.target(ctx, both["agreed"])["source_url"] == MUSEUM

    def test_a_site_that_is_not_settled_any_more_is_skipped(self) -> None:
        waiting = {**final(item()), "state": "waiting", "agreed": [], "reason": "not answered"}
        plan = P.build_links({A1: waiting}, {A1: context()}, live(live_row()))
        assert plan.links == [] and plan.skipped[0]["reason"] == "not-settled"

    def test_the_step_renders_through_the_shared_statement(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(QR, "OUT", tmp_path / "qid_repair")
        plan = P.build_links({A1: final(item())}, {A1: context()}, live(live_row()))
        out = P.write_links(tmp_path / "identity", "2026-12-22", plan, WRITTEN)
        assert out == tmp_path / "qid_repair" / "ids" / "2026-12-22" / "step-001"
        sql = (out / "APPLY.sql").read_text(encoding="utf-8")
        assert "2026-12-22_ids-links-001" in sql and "INSERT INTO site_external_ids" in sql
        wave, rows = P.L5K.delivered(1, P.step_wave("2026-12-22"))
        assert len(rows) == 2 and wave.run_stamp == "2026-12-22_ids-links-001"
        with pytest.raises(waves.WaveError, match="a wave is planned once"):
            P.write_links(tmp_path / "identity", "2026-12-22", RP.LinkPlan(skipped=[{"x": 1}]), "")
        skips = tmp_path / "identity" / "ids" / "waves" / "2026-12-22" / P.SKIPPED_FILE
        assert common.read_jsonl(skips) == [], "the refused plan left the skips alone"

    @pytest.mark.parametrize(
        ("now", "reason"),
        [
            (None, "gone"),
            (live_row(scope_status="retired"), "not-live"),
            (live_row(links=(("wikidata_qid", "Q5"),)), "changed-since-the-question"),
            (live_row(name="Limyra"), "changed-since-the-question"),
        ],
    )
    def test_a_site_that_moved_is_skipped(self, now: Any, reason: str) -> None:
        state = live(now) if now else live()
        plan = P.build_links({A1: final(item())}, {A1: context()}, state)
        assert plan.links == [] and [s["reason"] for s in plan.skipped] == [reason]

    def test_an_item_a_curated_row_or_the_wave_gives_to_another_is_skipped(self) -> None:
        holders = {"Q700": [{"site_id": C1, "name": "a hidden row"}]}
        plan = P.build_links(
            {A1: final(item())}, {A1: context()}, live(live_row(), holders=holders)
        )
        assert plan.skipped[0]["reason"] == "item-carried-by-another-site"
        rows = {A1: final(item()), B1: final(item(B1), B1)}
        plan = P.build_links(rows, {A1: context(), B1: context(B1)}, live(live_row(), live_row(B1)))
        assert [s["reason"] for s in plan.skipped] == ["item-planned-for-another-site"] * 2

    def test_two_sites_with_nothing_are_not_each_others_twins(self) -> None:
        asked = {s: context(s, **GENERIC) for s in (A1, B1)}
        links = (("wikidata_qid", "Q1"), ("enwiki_title", "Taula"))
        rows = [live_row(s, links, source_url=WP + "Taula") for s in (A1, B1)]
        plan = P.build_links({s: final(none(s), s) for s in (A1, B1)}, asked, live(*rows))
        assert plan.skipped == [] and len(plan.links) == 6


def landed_at(at: str = WRITTEN) -> dict[str, dict[str, str]]:
    return {A1: {"stamp": "stamp-1", "at": at}}


class TestTheResult:
    ASKED = {
        A1: context(),
        B1: context(B1),
        C1: context(C1, qids=["Q700"], enwiki=["Limyra"]),
    }
    FINAL = [final(item()), final(none(B1), B1), final(item(C1), C1)]

    def rows(self, written: Any, found: dict[str, Finding]) -> dict[str, dict[str, Any]]:
        got = P.result_rows(self.FINAL, self.ASKED, written, found, "RESULT.jsonl")
        return {r["site_id"]: r for r in got}

    def test_what_is_closed_and_what_is_open(self) -> None:
        rows = self.rows({}, {})
        assert {s: r["closed"] for s, r in rows.items()} == {A1: False, B1: True, C1: True}
        assert {s for s, r in rows.items() if r["to_write"]} == {A1}
        listed = list(rows.values())
        assert P.open_identities(listed, {A1: [], "never-asked": []}) == [A1, "never-asked"]
        assert set(P.writable(self.FINAL, self.ASKED)) == {A1}

    def test_only_a_finding_of_the_review_is_closed_and_dated_by_its_evidence(self) -> None:
        assert all(r["closing"] is None for r in self.rows(landed_at(), {}).values())
        found = {s: Finding(REVIEWED, "item") for s in (A1, B1, C1)}
        closing = {s: r["closing"] for s, r in self.rows(landed_at(), found).items()}
        assert {s: (r["outcome"], r["evidence"], r["at"]) for s, r in closing.items()} == {
            A1: ("fixed", {"run_stamp": "stamp-1"}, WRITTEN),
            B1: ("no-source", {"path": "RESULT.jsonl"}, ANSWERED),
            C1: ("confirmed", {"path": "RESULT.jsonl", "quote": ARTICLE_TEXT}, ANSWERED),
        }
        keys = {"site_id", "aspect", "outcome", "evidence", "by", "at"}
        assert all(set(r) == keys and r["aspect"] == "identity" for r in closing.values())

    def test_a_write_that_left_the_part_the_review_named_is_a_confirmation(self) -> None:
        """`goal_status.py` takes `fixed` only for a write to the named part."""
        ctx = context(qids=["Q1"], enwiki=["Limyra"])
        for part, outcome in (("item", "fixed"), ("article", "confirmed")):
            found = {A1: Finding(REVIEWED, part)}
            (got,) = P.result_rows([final(item())], {A1: ctx}, landed_at(), found, "R")
            assert got["closing"]["outcome"] == outcome and got["closed"]

    def test_a_finding_newer_than_the_evidence_stays_open(self) -> None:
        rows = self.rows(landed_at(), {s: Finding(REVIEWED_AGAIN, "item") for s in (A1, B1, C1)})
        assert all(r["closing"] is None and not r["closed"] for r in rows.values())
        # a write older than the answers is the write of an earlier answer
        old = self.rows(landed_at("2026-12-22 01:30:00+00"), {})[A1]
        assert old["to_write"] and not old["closed"] and old["stamp"] is None

    def test_the_sites_a_newer_finding_asks_again(self) -> None:
        shown = {s: I.links_of(context(s)) for s in (A1, B1, C1)}
        newer = {s: Finding(REVIEWED_AGAIN, "item") for s in (A1, B1, C1)}

        def again(written: Any, found: Any, skipped: Any = (), points: Any = shown) -> set[str]:
            rows = list(self.rows(written, found).values())
            return set(P.ask_again(rows, self.ASKED, found, skipped, points))

        assert again({}, newer) == {B1, C1}, "the write of the first is still to come"
        carried = {"site_id": A1, "wave": "w", "reason": P.CARRIED, "note": "", "read_at": WRITTEN}
        assert again({}, newer, skipped=[carried]) == {A1, B1, C1}, "the wave will not write it"
        assert again(landed_at(), newer) == {A1, B1, C1}
        assert again(landed_at("2026-12-22 09:00:00+00"), newer) == {B1, C1}, "written after it"
        assert again(landed_at(), {s: Finding(REVIEWED, "item") for s in newer}) == set()
        assert again(landed_at(), newer, points={}) == set(), "no site of the map any more"

    def test_an_unplaced_site_is_listed_and_asked_again_once_its_point_moves(self) -> None:
        ctx = context(qids=["Q700"], enwiki=["Limyra"])
        state = {**final(item(verdict="UNPLACED")), "state": "unplaced"}
        found = {A1: Finding(REVIEWED, "item")}
        (got,) = P.result_rows([state], {A1: ctx}, {}, found, "R")
        assert not got["closed"] and got["closing"] is None and not got["to_write"]
        (listed,) = P.unplaced_rows([got], {A1: ctx})
        assert listed["item"] == "Q700" and listed["record_carries_it"] is True
        now = I.links_of(ctx)
        assert P.ask_again([got], {A1: ctx}, found, (), {A1: now}) == {}
        moved = P.ask_again([got], {A1: ctx}, found, (), {A1: {**now, "lat": LAT + 1}})
        assert moved == {A1: (f"lat: {LAT} -> {LAT + 1}", ctx["exported_at"])}

    @pytest.mark.parametrize("state", ["disputed", "duplicate", "unplaced"])
    def test_a_site_no_wave_writes_is_asked_again_once_its_record_changed(self, state: str) -> None:
        agreed = [] if state == "disputed" else final(item())["agreed"]
        (got,) = P.result_rows(
            [{**final(item()), "state": state, "agreed": agreed}], {A1: context()}, {}, {}, "R"
        )
        now = I.links_of(context())
        assert P.ask_again([got], {A1: context()}, {}, (), {A1: now}) == {}
        other = {**now, "qids": ["Q900"]}
        assert set(P.ask_again([got], {A1: context()}, {}, (), {A1: other})) == {A1}
        ours = {**got, "stamp": "stamp-1"}
        assert P.ask_again([ours], {A1: context()}, {}, (), {A1: other}) == {}, "this lane wrote it"

    def test_a_site_its_wave_found_changed_is_asked_again_on_an_export_read_after_that(
        self,
    ) -> None:
        (got,) = P.result_rows([final(item())], {A1: context()}, {}, {}, "R")
        now = {A1: I.links_of(context())}
        skip = {"site_id": A1, "wave": "w", "reason": P.MOVED, "note": "n", "read_at": WRITTEN}

        def again(skips: Any, found: Any = {}) -> dict[str, Any]:  # noqa: B006 - read only
            return P.ask_again([got], {A1: context()}, found, skips, now)

        assert again([]) == {}, "its write is still to come"
        assert again([skip]) == {A1: ("wave w: n", WRITTEN)}
        assert again([{**skip, "read_at": "2026-12-22T01:59:59+00:00"}]) == {}, "asked since"
        assert again([{**skip, "reason": P.CARRIED}]) == {}, "D14 decides"
        late = Finding(REVIEWED_AGAIN, "item")
        assert again([skip], {A1: late})[A1][1] == REVIEWED_AGAIN, "the later of the two counts"

    def test_the_read_back_names_what_deviates(self) -> None:
        plan = P.build_links({A1: final(item())}, {A1: context()}, live(live_row())).links
        good = live_row(links=(("wikidata_qid", "Q700"), ("enwiki_title", "Limyra")))
        assert P.landed(plan, live(good))[0]["state"] == "landed"
        bad = P.landed(plan, live(live_row()))[0]
        assert bad["state"] == "deviates" and "wikidata_qid is []" in bad["detail"]
        assert P.landed(plan, live())[0]["detail"] == "the site is gone"

    def test_a_skip_for_another_record_s_item_is_given_back_once_the_item_is_free(self) -> None:
        goals = {A1: {"wikidata_qid": "Q700"}}
        skips = [{"site_id": A1, "wave": "w1", "reason": reason} for reason in (P.CARRIED, "gone")]
        assert P.released(skips, goals, {"Q700": [{"site_id": C1}]}) == set(), "a hidden record"
        assert P.released(skips, goals, {}) == {(A1, "w1")}
        assert P.released(skips, {}, {}) == set(), "the export still shows the duplicate"


# ------------------------------------------------------------------------------ the command line
class TestTheLane:
    @pytest.fixture
    def tree(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        run = tmp_path / "identity"
        monkeypatch.setattr(QR, "OUT", tmp_path / "qid_repair")
        # a wave is chosen after the answers it writes
        monkeypatch.setattr(RUN, "_now", lambda: "2026-12-22T04:00:00+00:00")
        exported = export_of([row(A1), row(B1, name="Nowhere Kalesi")])
        monkeypatch.setattr(I.export, "load_export", lambda path: exported)
        common.write_jsonl(run / "DUP_DECISIONS.jsonl", [])
        common.write_jsonl(
            run / "ids" / I.CANDIDATES_FILE,
            [{"site_id": r["id"], "candidates": [], "searched_as": I.searched_as(r)}
             for r in exported.shown],
        )  # fmt: skip
        cache = tmp_path / I.wiki_cache_dir(Path()).as_posix()
        cache.mkdir(parents=True)
        (cache / "INDEX.jsonl").write_text("", encoding="utf-8")
        for stage in (I.WEB, I.CONFIRM):
            seed(run / "ids" / stage / R.PAGES_DIR)
            (run / "ids" / stage / R.TITLES_FILE).write_text(
                json.dumps({"titles": TITLES}), encoding="utf-8"
            )
        return tmp_path

    def go(self, tree: Path, *argv: str) -> int:
        return RUN.main(["--run-dir", str(tree / "identity"), "--root", str(tree), "--lane", "ids", *argv])  # fmt: skip

    def stage(
        self, tree: Path, stage: str, texts: dict[str, Any], *options: str,
        command: str = "export", now: str = ANSWERED,
    ) -> list[str]:  # fmt: skip
        """One round exported, answered and imported; the sites it asked."""
        out = tree / "identity" / "ids" / stage
        handoff = tree / f"{stage}-{len(R.load_rounds(out)) + 1}"
        argv = [command, "--stage", stage, "--handoff", str(handoff), *options]
        assert self.go(tree, *argv) == 0
        record = R.load_rounds(out)[-1]
        answer_all(handoff, record, I.spec(stage), texts, now=now)
        assert self.go(tree, "import", "--stage", stage, "--round", record.name) == 0
        return record.sites

    def production(
        self, monkeypatch: pytest.MonkeyPatch, state: dict[str, Any], **holders: Any
    ) -> None:
        """The live reads of the wave commands: the site, who carries an item, the journal."""

        def reader(sql: str) -> list[dict[str, Any]]:
            assert sql.startswith("SELECT")
            if "remediation_change_log" in sql:
                assert "2026-12-22_ids-links-001" in sql
                return [{"site_id": A1, "at": WRITTEN}] if state["ext"] else []
            return holders.get("holders", []) if "e.value AS qid" in sql else [state]

        monkeypatch.setattr(RUN, "read_only_reader", lambda: reader)

    def written(self, state: dict[str, Any]) -> None:
        state["ext"] = [{"kind": "wikidata_qid", "value": "Q700"}, {"kind": "enwiki_title", "value": "Limyra"}]  # fmt: skip

    def show(self, monkeypatch: pytest.MonkeyPatch, *rows: Any, at: str = "", **links: Any) -> None:
        """A fresh export: these rows, `links` as `site id -> item`."""
        ids_ = [ext(s, "wikidata_qid", v) for s, v in links.items()]
        ids_ += [ext(s, "enwiki_title", "Limyra") for s in links]
        exported = export_of(list(rows), ext_ids=ids_)
        if at:
            exported = replace(exported, exported_at=at)
        monkeypatch.setattr(I.export, "load_export", lambda path: exported)

    def findings(self, tree: Path, *rows: dict[str, Any]) -> list[str]:
        common.write_jsonl(tree / "identity.jsonl", rows)
        return ["--findings", str(tree / "identity.jsonl")]

    def test_two_stages_a_wave_a_step_a_read_back_and_the_lists(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run, state = tree / "identity" / "ids", live_row()
        self.production(monkeypatch, state)
        texts = {A1: item(), B1: none(B1)}
        self.stage(tree, I.WEB, texts)
        assert self.go(tree, "result") == 0
        assert (run / P.OPEN_FILE).read_text("utf-8").split() == [A1, B1], "one reader is not two"
        self.stage(tree, I.CONFIRM, texts)
        capsys.readouterr()

        assert self.go(tree, "result") == 0
        got = json.loads(capsys.readouterr().out)
        assert got["by_state"] == {"item": 1, "none": 1} and got["to_write"] == 1
        assert (run / P.OPEN_FILE).read_text("utf-8").split() == [A1]
        assert common.read_jsonl(run / P.CLOSING_FILE) == [], "the review found nothing to close"

        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 1
        assert "neither planned nor skipped" in capsys.readouterr().err
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 0
        assert (tree / "qid_repair" / "ids" / "2026-12-22" / "step-001" / "APPLY.sql").exists()
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 1, "nothing is written yet"
        self.written(state)
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 0
        assert self.go(tree, "result") == 0
        assert (run / P.OPEN_FILE).read_text("utf-8") == ""
        written = {A1: {"stamp": "2026-12-22_ids-links-001", "at": WRITTEN}}
        assert waves.landed_sites(run) == written

        # a driver that starts over after a restart: the plan is refused, the record of the write stays
        capsys.readouterr()
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 1
        assert "a wave is planned once" in capsys.readouterr().err
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 0
        assert waves.landed_sites(run) == written
        assert self.go(tree, "wave", "--wave", "2026-12-23") == 1, "no site is left"

    def test_a_write_the_journal_does_not_hold_is_not_recorded_as_landed(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        state = live_row()
        self.production(monkeypatch, state)
        for stage in (I.WEB, I.CONFIRM):
            self.stage(tree, stage, {A1: item(), B1: none(B1)})
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 0
        self.written(state)
        monkeypatch.setattr(RUN, "read_only_reader", lambda: lambda sql: [] if "log" in sql else [state])  # fmt: skip
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 1
        assert "the journal holds no write" in capsys.readouterr().err
        assert waves.landed_sites(tree / "identity" / "ids") == {}

    def test_a_duplicate_goes_on_once_d14_has_decided(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run, two = tree / "identity" / "ids", [row(A1), row(B1, name="Nowhere Kalesi")]
        self.show(monkeypatch, *two, row(C1, name="Twin"), **{C1: "Q700"})
        for stage in (I.WEB, I.CONFIRM):
            self.stage(tree, stage, {A1: item(), B1: none(B1)})
        assert self.go(tree, "result") == 0
        assert [r["site_id"] for r in common.read_jsonl(run / P.DUPLICATES_FILE)] == [A1]
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 1
        self.show(monkeypatch, *two)
        assert self.go(tree, "result") == 0
        assert common.read_jsonl(run / P.DUPLICATES_FILE) == []
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert waves.load_wave(run, "2026-12-22")["sites"] == [A1]

    def test_a_wave_gives_a_site_back_once_no_hidden_record_carries_its_item(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run, holders = tree / "identity" / "ids", [{"qid": "Q700", "site_id": C1, "name": "hidden"}]
        self.production(monkeypatch, live_row(), holders=holders)
        for stage in (I.WEB, I.CONFIRM):
            self.stage(tree, stage, {A1: item(), B1: none(B1)})
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 0
        assert self.go(tree, "wave", "--wave", "2026-12-23") == 1, "still carried"
        holders.clear()
        monkeypatch.setattr(RUN, "_now", lambda: "2099-01-01T00:00:00+00:00")
        assert self.go(tree, "wave", "--wave", "2026-12-23") == 0
        assert waves.load_wave(run, "2026-12-23")["sites"] == [A1]
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 1, "a later wave has it"
        assert self.go(tree, "plan-links", "--wave", "2026-12-23") == 0

    def test_a_site_the_review_flags_again_is_asked_again_by_every_stage(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = tree / "identity" / "ids"
        shown = [row(A1), row(B1, name="Nowhere Kalesi")]
        self.show(monkeypatch, *shown, **{A1: "Q700"})
        texts, first = {A1: item(), B1: none(B1)}, self.findings(tree, review_row(A1, "item"))
        self.stage(tree, I.WEB, texts, *first)
        self.stage(tree, I.CONFIRM, texts)
        monkeypatch.setattr(RUN, "_now", lambda: "2026-12-30T00:00:00+00:00")

        def result(options: list[str]) -> tuple[list[Any], list[str]]:
            assert self.go(tree, "result", *options) == 0
            closing = common.read_jsonl(run / P.CLOSING_FILE)
            opened = (run / P.OPEN_FILE).read_text("utf-8").split()
            return [(r["site_id"], r["outcome"], r["at"]) for r in closing], opened

        assert result(first) == ([(A1, "confirmed", ANSWERED)], []), "dated by its last answer"
        again = self.findings(tree, review_row(A1, "item", REVIEWED_AGAIN))
        assert result(again) == ([], [A1]), "an answer older than the review closes nothing"
        moved = ["export-moved", "--stage", I.WEB, "--handoff", str(tree / "h9")]
        assert self.go(tree, *moved) == 1 and "needs --findings" in capsys.readouterr().err
        assert self.go(tree, *moved, *again) == 1 and "run export.py" in capsys.readouterr().err
        self.show(monkeypatch, *shown, at="2026-12-22 09:00:00+00", **{A1: "Q700"})
        t1, t2 = "2026-12-22T10:00:00+00:00", "2026-12-22T11:00:00+00:00"
        assert self.stage(tree, I.WEB, texts, *again, command="export-moved", now=t1) == [A1]
        assert result(again) == ([], [A1]), "the second answer is the one to the earlier question"
        assert self.stage(tree, I.CONFIRM, texts, command="export-moved", now=t2) == [A1]
        assert result(again) == ([(A1, "confirmed", t2)], [])
        assert self.go(tree, *moved, *again) == 1
        assert "no decided site is to be asked again" in capsys.readouterr().err

    def test_a_site_written_and_asked_again_is_open_for_a_new_wave(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run, state = tree / "identity" / "ids", live_row()
        self.production(monkeypatch, state)
        texts = {A1: item(), B1: none(B1)}
        for stage in (I.WEB, I.CONFIRM):
            self.stage(tree, stage, texts)
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 0
        self.written(state)
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 0
        shown = [row(A1), row(B1, name="Nowhere Kalesi")]
        self.show(monkeypatch, *shown, at="2026-12-22 09:00:00+00", **{A1: "Q700"})
        again = self.findings(tree, review_row(A1, "item", REVIEWED_AGAIN))
        lost = [q(ENT.format("Q700"), "Limyra"), q(WP + "Limyra", ARTICLE_TEXT)]
        gone = {A1: none(**ABOUT, quotes=[*none()["quotes"], *lost])}
        late = "2026-12-22T10:00:00+00:00"
        self.stage(tree, I.WEB, gone, *again, command="export-moved", now=late)
        self.stage(tree, I.CONFIRM, gone, command="export-moved", now=late)
        assert self.go(tree, "result", *again) == 0
        (got,) = [r for r in common.read_jsonl(run / P.RESULT_FILE) if r["site_id"] == A1]
        assert got["to_write"] and got["stamp"] is None, "the first write is of the earlier answer"
        assert self.go(tree, "wave", "--wave", "2026-12-23") == 0
        assert waves.load_wave(run, "2026-12-23")["sites"] == [A1]

    @pytest.mark.parametrize("written", ["Q700", "Q900"])
    def test_a_site_another_lane_wrote_after_its_answers_is_asked_again_and_closes(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
        written: str,
    ) -> None:  # fmt: skip
        """D13 writes the links the readers name (Q700) or others (Q900) between the answers and the
        wave. The site has an item now, so it is in the population of no fresh export."""
        run, state = tree / "identity" / "ids", live_row()
        self.production(monkeypatch, state)
        texts = {A1: item(), B1: none(B1)}
        for stage in (I.WEB, I.CONFIRM):
            self.stage(tree, stage, texts)
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        state["ext"] = [{"kind": "wikidata_qid", "value": written}, {"kind": "enwiki_title", "value": "Limyra"}]  # fmt: skip
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 0
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 0, "nothing planned, nothing lost"
        options = self.findings(tree)
        moved = ["export-moved", "--stage", I.WEB, "--handoff", str(tree / "h9"), *options]
        capsys.readouterr()
        assert self.go(tree, *moved) == 1 and "run export.py" in capsys.readouterr().err

        shown = [row(A1), row(B1, name="Nowhere Kalesi")]
        self.show(monkeypatch, *shown, at="2026-12-22 09:00:00+00", **{A1: written})
        assert self.go(tree, "result", *options) == 0
        assert json.loads(capsys.readouterr().out)["ask_again"] == 1
        if written == "Q900":
            texts[A1] = item(stored_about="Q900 is a hill.")
            texts[A1]["quotes"] = [*texts[A1]["quotes"], q(ENT.format("Q900"), "Beydaglari")]
            for stage in (I.WEB, I.CONFIRM):
                store(run / stage / R.PAGES_DIR, ENT.format("Q900"),
                      entity("Q900", "Beydaglari", LAT, LON), content_type="application/json")  # fmt: skip
        late = "2026-12-22T10:00:00+00:00"
        seen = self.stage(tree, I.WEB, texts, *options, command="export-moved", now=late)
        assert seen == [A1]
        self.stage(tree, I.CONFIRM, texts, command="export-moved", now=late)
        assert self.go(tree, "result", *options) == 0
        opened = (run / P.OPEN_FILE).read_text("utf-8").split()
        assert opened == ([] if written == "Q700" else [A1])
        assert self.go(tree, *moved) == 1, "asked once"
        monkeypatch.setattr(RUN, "_now", lambda: "2026-12-22T11:00:00+00:00")
        code = self.go(tree, "wave", "--wave", "2026-12-23")
        assert code == (1 if written == "Q700" else 0)
        if written == "Q900":
            assert self.go(tree, "plan-links", "--wave", "2026-12-23") == 0
            (plan,) = P.planned_rows("2026-12-23")
            assert (plan.old_value, plan.new_value) == ("Q900", "Q700")

    def test_one_of_two_records_given_one_item_goes_on_once_the_review_names_it(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for stage in (I.WEB, I.CONFIRM):
            self.stage(tree, stage, {A1: item(), B1: item(B1)})
        assert self.go(tree, "result") == 0
        run, shown = tree / "identity" / "ids", [row(A1), row(B1, name="Nowhere Kalesi")]
        assert len(common.read_jsonl(run / P.DUPLICATES_FILE)) == 2
        self.show(monkeypatch, *shown, at="2026-12-22 09:00:00+00")
        found = self.findings(tree, review_row(B1, "item", REVIEWED_AGAIN))
        late, gone = "2026-12-22T10:00:00+00:00", {B1: none(B1)}
        assert self.stage(tree, I.WEB, gone, *found, command="export-moved", now=late) == [B1]
        self.stage(tree, I.CONFIRM, gone, command="export-moved", now=late)
        assert self.go(tree, "result", *found) == 0
        assert common.read_jsonl(run / P.DUPLICATES_FILE) == []
        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert waves.load_wave(run, "2026-12-22")["sites"] == [A1]

    def test_the_exports_leave_out_what_d13_has_not_finished(
        self, tree: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run = tree / "identity"
        asks = ["export", "--stage", I.WEB, "--handoff", str(tree / "h9"), "--exclude-retarget"]
        assert self.go(tree, *asks) == 1
        assert "run funnel.py first" in capsys.readouterr().err
        common.write_jsonl(run / "IDENTITY_FUNNEL.jsonl", [{"id": A1}, {"id": B1}])
        assert self.go(tree, *asks) == 1, "D13 has asked neither"
        assert "no question to ask" in capsys.readouterr().err
        lane = run / RP.DIR
        lane.mkdir(parents=True)
        states = [{"site_id": A1, "state": "confirmed"}, {"site_id": B1, "state": "keep"}]
        held = {"site_id": C1, "state": "held"}
        common.write_jsonl(lane / "RESULT.jsonl", [*states, held])
        assert RUN.retarget_open(run) == {A1, C1}, "a later funnel need not list what D13 asked"
        common.write_jsonl(lane / "RESULT.jsonl", states)
        assert RUN.retarget_open(run) == {A1}
        chain = [{"site_id": A1, "stage": s, "stamp": "s", "at": WRITTEN} for s in RP.CHAIN[:4]]
        common.write_jsonl(RP.chain_path(run), chain[:3])
        assert RUN.retarget_open(run) == {A1}, "its point is still the town's"
        (tree / "hold.txt").write_text(f"{B1}\n", encoding="utf-8")
        assert self.go(tree, *asks, "--hold", str(tree / "hold.txt")) == 1
        common.write_jsonl(RP.chain_path(run), chain)
        assert RUN.retarget_open(run) == set()
        assert self.go(tree, *asks, "--hold", str(tree / "hold.txt")) == 0
        assert R.load_rounds(run / "ids" / I.WEB)[0].sites == [A1]

    def test_the_goal_status_takes_the_closing_file_as_it_is(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The hand-over: three findings (written, unplaced and none) beside sites the review found
        nothing wrong with; `goal_status.py close` proves every row of the file or appends none."""
        goal = pytest.importorskip("goal_status", reason="goal_status.py is another builder's")
        run, state = tree / "identity" / "ids", live_row()
        self.production(monkeypatch, state)
        rows = [review_row(A1, "article"), review_row(B1, "picture")]
        options = self.findings(tree, *rows)
        for stage, more in ((I.WEB, options), (I.CONFIRM, [])):
            self.stage(tree, stage, {A1: item(), B1: none(B1)}, *more)
        for command in ("wave", "plan-links"):
            assert self.go(tree, command, "--wave", "2026-12-22") == 0
        self.written(state)
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 0
        assert self.go(tree, "result", *options) == 0
        closing = common.read_jsonl(run / P.CLOSING_FILE)
        assert [r["site_id"] for r in closing] == [A1], "the picture is the picture lane's"
        campaign = tree / "campaign"
        reviewed = {A1: {"status": "wrong", "part": "article", "detail": "d"}, B1: {"status": "wrong", "part": "picture", "detail": "d"}}  # fmt: skip
        common.write_jsonl(campaign / goal.REVIEW, [
            {"site_id": s, "name": s, "round": 1, "at": REVIEWED, "aspects": {"identity": found}}
            for s, found in reviewed.items()
        ])  # fmt: skip
        journal = [
            {"id": n, "applied_at": WRITTEN, "run_stamp": "2026-12-22_ids-links-001",
             "table_name": "site_external_ids", "column_name": "value", "row_pk": f"{A1}/{kind}",
             "site_id": A1}
            for n, kind in enumerate(("wikidata_qid", "enwiki_title"))
        ]  # fmt: skip
        got = goal.close(campaign, closing, root=tree, read=lambda sql: journal,
                         clock=lambda: "2026-12-22T06:00:00+00:00")  # fmt: skip
        assert got["appended"] == 1 and got["outcomes"] == {"fixed": 1}

    def test_an_unknown_command_of_the_lane_is_refused(
        self, tree: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert self.go(tree, "handoffs", "--wave", "2026-12-22") == 1
        assert "no command 'handoffs' in lane ids" in capsys.readouterr().err
