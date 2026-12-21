"""The ids lane: which item and article is this very site - the question, its gates, the agreement of two
independent readers, the link step and the lists the other lanes read.

DB-less and offline: the leads come from fake Wikidata reads, every cited page is stored beforehand,
the live read is a fake reader that answers by the statement it is sent.
"""

from __future__ import annotations

import json
import sys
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


def q(url: str, quote: str) -> dict[str, str]:
    return {"url": url, "quote": quote}


def row(sid: str = A1, **over: Any) -> dict[str, Any]:
    return site(
        id=sid, lat=LAT, lon=LON, country="Turkey", **{"name": "Limyra Antik Kenti", **over}
    )


def context(sid: str = A1, **over: Any) -> dict[str, Any]:
    leads = [
        {"qid": "Q700", "label": "Limyra", "description": "ancient city", "metres": 120,
         "enwiki": "Limyra", "found_by": [I.AROUND]},
    ]  # fmt: skip
    ctx = I.context(row(sid), ["the record carries no Wikidata item"], {}, ["Limyra"], leads,
                    {"Q700": [{"site_id": B1, "name": "Other Limyra"}]}, [], "2026-12-21")  # fmt: skip
    return {**ctx, **over}


def item(sid: str = A1, **over: Any) -> dict[str, Any]:
    return {
        "site_id": sid, "verdict": "ITEM", "qid": "Q700", "enwiki_title": "Limyra",
        "source_url": None, "why": "Its item and its article are about the ancient city.",
        "quotes": [q(ENT.format("Q700"), '"value": "Limyra"'), q(WP + "Limyra", ARTICLE_TEXT)], **over,
    }  # fmt: skip


def none(sid: str = A1, **over: Any) -> dict[str, Any]:
    return {
        "site_id": sid, "verdict": "NONE", "qid": None, "enwiki_title": None, "source_url": None,
        "why": "Searched Wikidata and tr.wikipedia; only the modern village has an item.",
        "quotes": [q(MUSEUM, MUSEUM_TEXT)], **over,
    }  # fmt: skip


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


def decide(tmp_path: Path, data: dict[str, Any], page: bytes | None = None, holders: Any = None,
           ctx: dict[str, Any] | None = None, titles: Any = None) -> R.Outcome:  # fmt: skip
    seed(tmp_path / "pages", page)
    env = R.Env(Q.Library(REPO, tmp_path / "pages"), titles or TITLES)
    ctx = ctx or context()
    return I.decide(I.parse(json.dumps(data), ctx), ctx, env, holders or {})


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
        assert C1 in I.population(self.exported(), [], [C1])
        with pytest.raises(common.IdentityError, match="1 flagged"):
            I.population(self.exported(), [], ["gone"])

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
        common.write_jsonl(leads, [{"site_id": A1, "candidates": []}])
        with pytest.raises(common.IdentityError, match="1 site.s. have no leads"):
            I.web_questions(tmp_path)
        common.write_jsonl(leads, [{"site_id": s, "candidates": []} for s in (A1, B1)])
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


# ------------------------------------------------------------------------------ the question
class TestTheQuestion:
    def test_the_prompt_shows_the_record_the_leads_and_who_carries_them(self) -> None:
        text = I.render(context())
        assert "name:         Limyra Antik Kenti" in text and "other names:  Limyra" in text
        assert "Q700 Limyra: ancient city; 120 m from the point" in text
        assert f"already the item of another record of the map: Other Limyra ({B1})" in text
        assert "the record carries no Wikidata item" in text
        assert "TWO READERS" not in text and "EARLIER ANSWER" not in text
        assert "AN EARLIER ANSWER" in I.render(context(), "qid: not proven")

    def test_the_second_reader_is_asked_the_same_question_and_told_of_no_answer(self) -> None:
        web = {A1: {"site_id": A1, "status": R.DECIDED, "data": none()}}
        asked = [R.Question(A1, context()), R.Question(B1, context(B1))]
        assert I.confirm_questions(asked, web) == [asked[0]]

    def test_the_two_open_stages_and_the_settling_one_have_their_roles(self) -> None:
        got = {s: I.spec(s, {}).role for s in (I.WEB, I.CONFIRM, I.SETTLE)}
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
            (item(verdict="MAYBE"), "is not one of ITEM, NONE"),
            (item(site_id=B1), "is not this question's"),
            (item(qid="Limyra"), "not a Wikidata item id"),
            (item(qid="Q701"), "a quote cites"),
            (item(quotes=[q(ENT.format("Q700"), "Limyra")]), "enwiki_title: a quote cites"),
            (item(enwiki_title="Limyra#History"), "is not an article title"),
            (none(qid="Q700"), "null for NONE"),
            (none(quotes=[]), "at least 1 quote"),
            (none(quotes=[q(ENT.format("Q1"), "x")]), "other than Wikidata"),
            (none(source_url="https://museum.example/other"), "a quote cites the page given"),
            (none(source_url=WP + "Limyra"), "names the article given"),
            (none(source_url=ENT.format("Q1")), "no page about the site"),
            (none(quotes=[q(MUSEUM, " Limyra ")]), "one quote has at least 8 characters"),
        ],
    )
    def test_the_rules_an_answer_can_break_on_its_own(
        self, data: dict[str, Any], problem: str
    ) -> None:
        with pytest.raises(R.AnswerError, match=problem):
            parse(data)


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

    def test_who_else_carries_the_item_is_recorded(self, tmp_path: Path) -> None:
        holders = {"Q700": [{"site_id": A1, "name": "me"}, {"site_id": B1, "name": "Other"}]}
        got = decide(tmp_path, item(), holders=holders)
        assert got.status == R.DECIDED
        assert got.data["carried_by"] == [{"site_id": B1, "name": "Other"}]


# ------------------------------------------------------------------------------ the agreement
def decision(data: dict[str, Any], status: str = R.DECIDED, **over: Any) -> dict[str, Any]:
    quotes = [{**x, "outcome": "found", "detail": ""} for x in data["quotes"]]
    facts_ = {"label": "Limyra", "note": "Q700: P625 0 m", "article": ""} if data["qid"] else None
    return {
        "site_id": data["site_id"], "status": status, "reason": "why", "round": "r1",
        "answered_by": "web_verifier:r1-b01",
        "data": {"carried_by": [], "facts": facts_, **data, "quotes": quotes, **over},
    }  # fmt: skip


class TestTheAgreement:
    def state(self, first: Any, second: Any = None, third: Any = None) -> dict[str, Any]:
        pack = lambda d: {} if d is None else {A1: d}  # noqa: E731
        (got,) = I.final_state({A1: first}, pack(second), pack(third))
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

    def test_a_third_reader_decides_between_two_and_a_third_opinion_disputes(self) -> None:
        first, second = decision(item()), decision(none())
        assert self.state(first, second)["reason"] == "ids-settle is not answered yet"
        got = self.state(first, second, decision(none()))
        assert got["state"] == "none" and got["agreed"][0] is second
        assert self.state(first, second, decision(item()))["agreed"][0] is first
        other = decision(item(qid="Q701"))
        assert self.state(first, second, other)["state"] == "disputed"

    def test_an_item_another_record_carries_is_a_duplicate_question(self) -> None:
        carried = [{"site_id": B1, "name": "Other"}]
        both = [decision(item(), carried_by=carried) for _ in range(2)]
        got = self.state(*both)
        assert got["state"] == "duplicate" and f"Other ({B1})" in got["reason"]

    def test_only_a_disagreement_is_settled_and_shows_both_answers(self) -> None:
        asked = [R.Question(s, context(s)) for s in (A1, B1)]
        web = {A1: decision(item()), B1: decision(none(B1))}
        confirm = {A1: decision(none()), B1: decision(none(B1))}
        (question,) = I.settle_questions(asked, web, confirm)
        text = I.render(question.context)
        assert question.site_id == A1 and "TWO READERS ANSWERED" in text
        assert "READER 1: ITEM Q700, article Limyra" in text and "READER 2: NONE" in text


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
    return {"site_id": sid, "state": state, "reason": "", "agreed": [decision(data)] * 2}


GENERIC = {"qids": ["Q1"], "enwiki": ["Taula"], "source_url": WP + "Taula"}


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
        named = none(source_url=MUSEUM)
        assert P.target(ctx, [decision(none()), decision(named)]) == {
            "wikidata_qid": None, "enwiki_title": None, "source_url": MUSEUM,
        }  # fmt: skip
        cells = P.cells(ctx, P.target(ctx, [decision(none())] * 2))
        assert cells == [
            ("wikidata_qid", "Q1", None), ("enwiki_title", "Taula", None),
            ("source_url", WP + "Taula", None),
        ]  # fmt: skip

    def test_the_step_renders_through_the_shared_statement(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(QR, "OUT", tmp_path / "qid_repair")
        plan = P.build_links({A1: final(item())}, {A1: context()}, live(live_row()))
        out = P.write_links(tmp_path / "identity", "2026-12-22", plan)
        assert out == tmp_path / "qid_repair" / "ids" / "2026-12-22" / "step-001"
        sql = (out / "APPLY.sql").read_text(encoding="utf-8")
        assert "2026-12-22_ids-links-001" in sql and "INSERT INTO site_external_ids" in sql
        wave, rows = P.L5K.delivered(1, P.step_wave("2026-12-22"))
        assert len(rows) == 2 and wave.run_stamp == "2026-12-22_ids-links-001"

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


class TestTheResult:
    def test_what_is_closed_what_is_open_and_the_rows_for_the_goal(self) -> None:
        asked = {A1: context(), B1: context(B1), C1: context(C1, qids=["Q700"], enwiki=["Limyra"])}
        states = [final(item()), final(none(B1), B1), final(item(C1), C1)]
        rows = P.result_rows(states, asked, {})
        assert {r["site_id"]: r["closed"] for r in rows} == {A1: False, B1: True, C1: True}
        assert P.open_identities(rows, {A1: [], "never-asked": []}) == [A1, "never-asked"]
        assert set(P.writable(states, asked)) == {A1}
        rows = P.result_rows(states, asked, {A1: "stamp-1"})
        closing = {r["site_id"]: r for r in P.closing_rows(rows, "RESULT.jsonl", "now")}
        assert {s: (r["outcome"], r["evidence"]) for s, r in closing.items()} == {
            A1: ("fixed", {"run_stamp": "stamp-1"}),
            B1: ("no-source", {"path": "RESULT.jsonl"}),
            C1: ("confirmed", {"path": "RESULT.jsonl", "quote": ARTICLE_TEXT}),
        }
        keys = {"site_id", "aspect", "outcome", "evidence", "by", "at"}
        assert all(set(r) == keys and r["aspect"] == "identity" for r in closing.values())

    def test_the_read_back_names_what_deviates(self) -> None:
        rows, asked = {A1: final(item())}, {A1: context()}
        good = live_row(links=(("wikidata_qid", "Q700"), ("enwiki_title", "Limyra")))
        assert P.landed(rows, asked, live(good), {})[0]["state"] == "landed"
        assert P.landed(rows, asked, live(live_row()), {A1: "gone: x"})[0]["state"] == "skipped"
        bad = P.landed(rows, asked, live(live_row()), {})[0]
        assert bad["state"] == "deviates" and "wikidata_qid is []" in bad["detail"]
        assert P.landed(rows, asked, live(), {})[0]["detail"] == "the site is gone"


# ------------------------------------------------------------------------------ the command line
class TestTheLane:
    @pytest.fixture
    def tree(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        run = tmp_path / "identity"
        monkeypatch.setattr(QR, "OUT", tmp_path / "qid_repair")
        exported = export_of([row(A1), row(B1, name="Nowhere Kalesi")])
        monkeypatch.setattr(I.export, "load_export", lambda path: exported)
        common.write_jsonl(run / "DUP_DECISIONS.jsonl", [])
        common.write_jsonl(
            run / "ids" / I.CANDIDATES_FILE,
            [{"site_id": s, "candidates": []} for s in (A1, B1)],
        )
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

    def stage(self, tree: Path, stage: str, texts: dict[str, Any]) -> None:
        handoff = tree / stage
        assert self.go(tree, "export", "--stage", stage, "--handoff", str(handoff)) == 0
        out = tree / "identity" / "ids" / stage
        (record,) = R.load_rounds(out)
        answer_all(handoff, record, I.spec(stage, {}), texts, now=ANSWERED)
        assert self.go(tree, "import", "--stage", stage, "--round", "r1") == 0

    def test_two_stages_a_wave_a_step_a_read_back_and_the_lists(
        self, tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run, state = tree / "identity" / "ids", live_row()

        def reader(sql: str) -> list[dict[str, Any]]:
            assert sql.startswith("SELECT")
            return [] if "e.value AS qid" in sql else [state]

        monkeypatch.setattr(RUN, "read_only_reader", lambda: reader)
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
        assert [r["outcome"] for r in common.read_jsonl(run / P.CLOSING_FILE)] == ["no-source"]

        assert self.go(tree, "wave", "--wave", "2026-12-22") == 0
        assert self.go(tree, "plan-links", "--wave", "2026-12-22") == 0
        assert (tree / "qid_repair" / "ids" / "2026-12-22" / "step-001" / "APPLY.sql").exists()
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 1, "nothing is written yet"
        state["ext"] = [{"kind": "wikidata_qid", "value": "Q700"}, {"kind": "enwiki_title", "value": "Limyra"}]  # fmt: skip
        assert self.go(tree, "verify", "--wave", "2026-12-22") == 0
        assert self.go(tree, "result") == 0
        assert (run / P.OPEN_FILE).read_text("utf-8") == ""
        assert waves.landed_sites(run) == {A1: "2026-12-22_ids-links-001"}

    def test_an_unknown_command_of_the_lane_is_refused(
        self, tree: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert self.go(tree, "handoffs", "--wave", "2026-12-22") == 1
        assert "no command 'handoffs' in lane ids" in capsys.readouterr().err
