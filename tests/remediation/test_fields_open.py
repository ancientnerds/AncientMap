"""Lane wd5s (`scripts/remediation/fields/open_fields.py`): the open and the flagged fields of a list
of sites, one question per site (campaign of 2026-12-21, owner decision D160).

What is pinned: which field is opened for which reason, that a sourced value is replaced only on a
finding and the finding stands in the question, the re-check and the journal; that a value nobody
could source stays; that a road or a region keeps its point and reaches the owner list; that a round
of a new run dates an epoch word by its band (D136) while a run built before keeps its text. Offline:
the harvest, the exports and the earlier runs are small files under a temporary directory.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

import opus_handoff as OH  # noqa: E402
import owner_list_final as F  # noqa: E402
import roles as RO  # noqa: E402
from fields import adversarial as AD  # noqa: E402
from fields import answers as A  # noqa: E402
from fields import classify as C  # noqa: E402
from fields import handoff as HO  # noqa: E402
from fields import open_fields as OF  # noqa: E402
from fields import owner_list as OL  # noqa: E402
from fields import plan as FP  # noqa: E402
from fields import population as POP  # noqa: E402
from fields import rule as R  # noqa: E402
from fields import wiki as W  # noqa: E402
from mechanical import apply as MA  # noqa: E402
from mechanical import lane as L  # noqa: E402

from tests.remediation import test_fields_adversarial as TAD  # noqa: E402
from tests.remediation import test_fields_plan as TP  # noqa: E402
from tests.remediation.test_fields_classify import SITE, TABLE, TestTheRun  # noqa: E402
from tests.remediation.test_fields_wd5 import (  # noqa: E402
    link,
    made_row,
    pin_adversarial,
    wd5_decision,
)

WD5S = R.OPEN_FIELDS
WIKI = "https://en.wikipedia.org/wiki/Temple_of_Hephaestus"
READ_AT = "2026-12-21T10:00:00+00:00"
BUILT = {"url": WIKI, "quote": "The temple was built in 449 BC."}


def review(round_no: int = 0, **aspects: Any) -> dict[str, Any]:
    fine = {"status": "ok", "detail": None, "quote": None, "proposed": None}
    named = ("location", "period", "site_type", "source_url")
    return {
        "site_id": SITE,
        "name": "Temple of Hephaestus",
        "round": round_no,
        "read_at": READ_AT,
        "aspects": {name: {**fine, **aspects.get(name, {})} for name in named},
    }


def moved(**over: Any) -> dict[str, Any]:
    """A row of D13's `HANDOFF_POINT_TYPE.jsonl`."""
    return {
        "site_id": SITE, "wave": "d13-w1", "name": "Temple of Hephaestus", "old_name": "Agora",
        "qid": "Q1", "enwiki_title": "Temple of Hephaestus", "old_qids": ["Q7"], "old_enwiki": [],
        "lat": 37.9756, "lon": 23.7214, "old_lat": 37.9755, "old_lon": 23.7215, "moved_m": 14,
        "quotes": [{"url": WIKI, "quote": "37.9756 N 23.7214 E"}], "item_label": "Hephaisteion",
        "item_description": "Doric temple in Athens", "ask": ["coordinates"], **over,
    }  # fmt: skip


def attempt(field: str, *, value: Any, quote: str, counted: bool = True, reason: str = "",
            round_no: int = 0) -> dict[str, Any]:  # fmt: skip
    return {
        "site_id": SITE, "field": field, "round": round_no, "counted": counted, "reason": reason,
        "answer": {"decision": "replace", "value": value, "period_name": None},
        "quotes": [{"source": WIKI, "quote": quote, "outcome": "found"}],
    }  # fmt: skip


class Bench:
    """A harvest, the exports of a wd5s run and the earlier runs, under `tmp`."""

    def __init__(self, tmp: Path) -> None:
        self.root, self.fields = tmp / "harvest", tmp / "fields"
        self.out = self.fields / "wd5s" / "2026-12-22"
        TestTheRun().write_harvest(self.root)
        for name in OF.HISTORY_RUNS:
            self.earlier(name)
        self.store()
        HO._write_jsonl(self.out / POP.LINKS_FILE, [{"site_id": SITE, "links": []}])
        HO._write_jsonl(self.out / POP.POINTS_FILE, [])
        self.made(made_row("period_start", -449) | {"site_id": SITE})
        self.names("Temple of Hephaestus", "Hephaisteion")
        self.written()

    def store(self, **over: Any) -> None:
        TestTheRun().stored(self.out, **over)

    def made(self, *rows: dict[str, Any]) -> None:
        HO._write_jsonl(self.out / POP.MADE_FILE, [{**row, "site_id": SITE} for row in rows])

    def names(self, *names: str) -> None:
        HO._write_jsonl(self.out / OF.NAMES_FILE, [{"site_id": SITE, "names": list(names)}])

    def written(self, **columns: str) -> None:
        rows = [{"site_id": SITE, "column_name": c, "written_at": at} for c, at in columns.items()]
        HO._write_jsonl(self.out / OF.WRITTEN_FILE, rows)

    def earlier(self, name: str, decisions: Any = (), attempts: Any = ()) -> Path:
        run = self.fields / name
        run.mkdir(parents=True, exist_ok=True)
        HO._write_jsonl(run / HO.DECISIONS_FILE, list(decisions))
        HO._write_jsonl(run / HO.ATTEMPTS_FILE, list(attempts))
        return run

    def inputs(self, *reviews: dict[str, Any], referents: Any = ()) -> OF.Inputs:
        review_file, referent_file = self.root / "REVIEW.jsonl", self.root / "REFERENT.jsonl"
        HO._write_jsonl(review_file, list(reviews))
        HO._write_jsonl(referent_file, list(referents))
        return OF.read_inputs(
            self.out, review=review_file, referents=[referent_file], fields_dir=self.fields
        )

    def opened(self, *reviews: dict[str, Any], referents: Any = ()) -> tuple[dict[str, Any], Any]:
        skipped: Counter[str] = Counter()
        return OF.opened_fields(SITE, self.inputs(*reviews, referents=referents), skipped), skipped

    def build(self, *reviews: dict[str, Any], referents: Any = ()) -> dict[str, Any]:
        OF.build(
            self.root, self.out, listed={SITE: "asked"}, table=TABLE, fields_dir=self.fields,
            inputs=self.inputs(*reviews, referents=referents), facts={},
        )  # fmt: skip
        return HO.read_classified(self.out).get(SITE, {})


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


# ------------------------------------------------------------------------------ what is opened
class TestWhatIsOpened:
    def test_a_site_with_every_field_filled_and_no_finding_has_nothing_to_ask(
        self, bench: Bench
    ) -> None:
        assert bench.opened(review()) == ({}, Counter())

    def test_an_empty_field_is_open_whoever_emptied_it(self, bench: Bench) -> None:
        bench.store(period_start=None, site_type=None, source_url=None)
        bench.made(made_row("period_start", None, confidence="two_source"))
        opened, _ = bench.opened()
        assert {f: o["why"] for f, o in opened.items()} == {
            "period_start": "empty",
            "site_type": "empty",
            "source_url": "empty",
        }

    def test_a_finding_opens_a_sourced_value_and_is_the_reason(self, bench: Bench) -> None:
        bad = {"status": "wrong", "detail": "the page says 800 BC", "quote": "from 800 BC on",
               "proposed": "-800"}  # fmt: skip
        opened, _ = bench.opened(review(period=bad))
        assert list(opened) == ["period_start"]
        entry = opened["period_start"]
        assert entry["why"] == "review-wrong"
        assert entry["finding"]["text"] == "wrong: the page says 800 BC (proposed: -800)"
        [quoted] = entry["finding"]["quotes"]
        assert (quoted["url"], quoted["quote"]) == (None, "from 800 BC on")
        assert quoted["file"].endswith("REVIEW.jsonl")
        unclear, _ = bench.opened(review(site_type={"status": "unclear", "detail": "x"}))
        assert unclear["site_type"]["why"] == "review-unclear"

    def test_only_the_latest_round_of_a_review_speaks(self, bench: Bench) -> None:
        bad = {"status": "wrong", "detail": "x"}
        opened, _ = bench.opened(review(0, period=bad), review(1))
        assert opened == {}

    def test_a_value_written_after_the_review_read_it_is_not_asked(self, bench: Bench) -> None:
        bad = {"status": "wrong", "detail": "x"}
        bench.written(period_start="2026-12-21T09:59:59+00:00")
        assert "period_start" in bench.opened(review(period=bad))[0]
        bench.written(period_start="2026-12-21T10:00:01+00:00")
        opened, skipped = bench.opened(review(period=bad))
        assert opened == {} and skipped == {"stale-finding:period_start": 1}

    def test_a_wrong_location_asks_the_country_and_an_unclear_one_does_not(
        self, bench: Bench
    ) -> None:
        wrong, _ = bench.opened(review(location={"status": "wrong", "detail": "it is in Italy"}))
        assert {f: o["why"] for f, o in wrong.items()} == {
            "coordinates": "review-wrong",
            "country": "review-wrong",
        }
        unclear, _ = bench.opened(review(location={"status": "unclear", "detail": "x"}))
        assert list(unclear) == ["coordinates"]

    def test_a_moved_record_is_asked_its_point_start_and_type(self, bench: Bench) -> None:
        old = attempt("period_start", value="-449", quote="The Agora was laid out in 449 BC.")
        bench.earlier("wd5r/pilot2", attempts=[old])
        opened, _ = bench.opened(referents=[moved()])
        assert set(opened) == {"coordinates", "period_start", "site_type"}
        assert {o["why"] for o in opened.values()} == {"referent-changed"}
        finding = opened["coordinates"]["finding"]
        assert "'Agora' (Q7)" in finding["text"] and "37.9756, 23.7214" in finding["text"]
        assert finding["quotes"] == [{"url": WIKI, "quote": "37.9756 N 23.7214 E"}]
        # a place without a Wikidata item (D83) is named as one
        bare = moved(qid=None, item_label=None, item_description=None)
        text = bench.opened(referents=[bare])[0]["site_type"]["finding"]["text"]
        assert "'Temple of Hephaestus' now (no Wikidata item)" in text and "None" not in text
        # a quote found for the old place is no lead for the new one
        assert opened["period_start"]["earlier"] == []

    def test_a_point_no_lane_sourced_and_the_last_pass_left_open_is_asked(
        self, bench: Bench
    ) -> None:
        said = wd5_decision("coordinates", "unresolved", None, "37.9755, 23.7215")
        bench.earlier("wd5r/pilot2", decisions=[{**said, "site_id": SITE}])
        assert bench.opened()[0]["coordinates"]["why"] == "unsourced-point"
        # a later pass kept it on a quote
        bench.earlier("wd5-point/2026-11-20", decisions=[{**said, "site_id": SITE,
                                                          "decision": "keep"}])  # fmt: skip
        assert bench.opened()[0] == {}

    def test_a_sourced_point_is_not_asked(self, bench: Bench) -> None:
        said = wd5_decision("coordinates", "unresolved", None, "37.9755, 23.7215")
        bench.earlier("wd5r/pilot2", decisions=[{**said, "site_id": SITE}])
        bench.made(made_row("lat", "37.9755"), made_row("lon", "23.7215"))
        assert bench.opened()[0] == {}

    def test_what_earlier_passes_found_is_shown_newest_first(self, bench: Bench) -> None:
        bench.store(period_start=None)
        bench.earlier("wd5-reask", attempts=[attempt("period_start", value="-500", quote="old one",
                                                     counted=False, reason="too wide")])  # fmt: skip
        rejected = {
            **wd5_decision("period_start", "unresolved", None, None),
            "site_id": SITE,
            "adversarial": {"original": {"round": 0}, "reason": "it dates the gate"},
        }
        newer = attempt("period_start", value="-449", quote="new one")
        bench.earlier("wd5r/pilot2", decisions=[rejected], attempts=[newer, newer])
        earlier = bench.opened()[0]["period_start"]["earlier"]
        assert [(q["quote"], q["became"]) for q in earlier] == [
            (
                "new one",
                "answered replace '-449', not confirmed by the re-check: it dates the gate",
            ),
            ("old one", "answered replace '-500', not counted: too wide"),
        ]

    def test_a_field_this_lane_decided_is_not_asked_again_for_the_same_reason(
        self, bench: Bench
    ) -> None:
        bench.store(period_start=None)
        said = {**wd5_decision("period_start", "unresolved", None, None), "site_id": SITE}
        run = bench.earlier("wd5s/2026-12-21", decisions=[said])
        entry = {"why": "empty", "wd1": None, "made": None, "finding": None, "earlier": []}
        line = {"site_id": SITE, "asked": ["period_start"], "open": {"period_start": entry}}
        HO._write_jsonl(run / C.CLASSIFIED_FILE, [line])
        opened, skipped = bench.opened()
        assert opened == {} and skipped == {"asked-before:period_start": 1}
        # an answer the re-check rejected is asked once more, and no third time
        reject = {**said, "adversarial": {"verdict": "reject", "reason": "800 BC is stated"}}
        HO._write_jsonl(run / HO.DECISIONS_FILE, [reject])
        assert bench.opened() == ({"period_start": entry}, Counter())
        again = bench.earlier("wd5s/2026-12-21b", decisions=[reject])
        HO._write_jsonl(again / C.CLASSIFIED_FILE, [line])
        assert bench.opened()[0] == {}
        # another reason is another question
        assert list(bench.opened(referents=[moved()])[0]) == list(OF.REFERENT_FIELDS)


def confirmed(field: str, value: str, stored: Any, quote: str = "q", **over: Any) -> dict[str, Any]:
    quotes = [{"source": WIKI, "quote": quote, "outcome": "found"}]
    decision = {**wd5_decision(field, "replace", value, stored), "quotes": quotes}
    return {**decision, "site_id": SITE, "adversarial": {"verdict": "confirm", "reason": "r",
                                                         "round": 0}, **over}  # fmt: skip


def rejected(field: str, stored: Any) -> dict[str, Any]:
    return {**wd5_decision(field, "unresolved", None, stored), "site_id": SITE,
            "reasoning": "the page is about Pergamon",
            "adversarial": {"verdict": "reject", "reason": "the page is about Pergamon"}}  # fmt: skip


class TestWhatIsSettled:
    """A question is done when its value was written or kept or no source was found, not when an
    answer that was confirmed or held led to nothing."""

    def asked(self, bench: Bench, label: str, decisions: list[dict[str, Any]], opened: Any,
              refused: Any = (), *, accepted: bool = True, planned: bool = True) -> None:  # fmt: skip
        run = bench.earlier(f"wd5s/{label}", decisions=decisions)
        HO._write_jsonl(run / C.CLASSIFIED_FILE, [{"site_id": SITE, "asked": list(opened),
                                                   "open": opened}])  # fmt: skip
        if not planned:
            return
        wave = bench.fields / "wd5s" / "write" / label
        (wave / "s001").mkdir(parents=True, exist_ok=True)
        HO._write_json(wave / "WAVE.json", {"run": f"fields/wd5s/{label}", "steps": [[SITE]]})
        rows = [{"site_id": SITE, "column": c, "reason": why, "note": "n"} for c, why in refused]
        HO._write_jsonl(wave / "s001" / "SKIPPED.jsonl", rows)
        if accepted:
            HO._write_json(wave / "s001" / "ACCEPTED.json", {"deviations": 0})

    EMPTY = {"why": "empty", "wd1": None, "made": None, "finding": None, "earlier": []}

    def test_a_written_value_is_done_and_an_unplanned_one_waits(self, bench: Bench) -> None:
        bench.store(period_start=None)
        said = [confirmed("period_start", "-449", None)]
        self.asked(bench, "2026-12-20", said, {"period_start": self.EMPTY}, planned=False)
        assert bench.opened() == ({}, {"not-yet-written:period_start": 1})
        with pytest.raises(OF.OpenFieldsError, match="not-yet-written:period_start"):
            bench.build()
        self.asked(bench, "2026-12-20", said, {"period_start": self.EMPTY}, accepted=False)
        assert bench.opened()[1] == {"not-yet-written:period_start": 1}
        self.asked(bench, "2026-12-20", said, {"period_start": self.EMPTY})
        assert bench.opened()[1] == {"asked-before:period_start": 1}

    def test_a_refused_write_is_asked_again_at_most_once(self, bench: Bench) -> None:
        bench.store(period_start=None)
        said = [confirmed("period_start", "-449", None)]
        refused = [("period_start", "journal-disagrees")]
        self.asked(bench, "2026-12-20", said, {"period_start": self.EMPTY}, refused)
        assert list(bench.opened()[0]) == ["period_start"]
        self.asked(bench, "2026-12-21", said, {"period_start": self.EMPTY}, refused)
        assert bench.opened() == ({}, {"asked-before:period_start": 1})

    def test_a_held_field_is_asked_again_and_an_owners_veto_is_not(self, bench: Bench) -> None:
        bench.store(period_start=None)
        held = {**wd5_decision("period_start", "held", None, None), "site_id": SITE}
        self.asked(
            bench, "2026-12-20", [{**held, "via": "exhausted"}], {"period_start": self.EMPTY}
        )
        assert list(bench.opened()[0]) == ["period_start"]
        self.asked(bench, "2026-12-20", [{**held, "via": "owner"}], {"period_start": self.EMPTY})
        assert bench.opened()[0] == {}

    def place(self, bench: Bench, *decisions: dict[str, Any], refused: Any) -> Any:
        wrong = review(location={"status": "wrong", "detail": "it is in Italy"})
        first, _ = bench.opened(wrong)
        self.asked(bench, "2026-12-20", list(decisions), first, refused)
        return wrong

    def test_a_point_and_its_country_are_asked_again_together(self, bench: Bench) -> None:
        point = confirmed("coordinates", "40.8, 14.3", "37.9755, 23.7215", "40.8 N 14.3 E")
        wrong = self.place(bench, point, rejected("country", "Greece"),
                           refused=[("lat", "country-changes")])  # fmt: skip
        opened, _ = bench.opened(wrong)
        assert list(opened) == ["coordinates", "country"]

    def test_a_settled_partner_comes_along_with_what_the_run_said(self, bench: Bench) -> None:
        # the country was confirmed and refused, because no source gave the point
        point = {**wd5_decision("coordinates", "unresolved", None, "37.9755, 23.7215"),
                 "site_id": SITE}  # fmt: skip
        country = confirmed("country", "Italy", "Greece", "near Naples in Italy")
        wrong = self.place(bench, point, country, refused=[("country", "country-and-point")])
        opened, _ = bench.opened(wrong)
        assert {f: o["why"] for f, o in opened.items()} == {
            "coordinates": "place-refused",
            "country": "review-wrong",
        }
        finding = opened["coordinates"]["finding"]
        assert "country-and-point" in finding["text"] and "'Italy' was confirmed" in finding["text"]
        assert finding["quotes"] == [{"url": WIKI, "quote": "near Naples in Italy"}]
        line = bench.build(wrong)
        text = HO.render_prompt(line, line["asked"], rule=WD5S, period_rule=R.D136)
        assert "the point and the country would not have agreed" in text

    def test_a_place_that_was_written_brings_nothing_along(self, bench: Bench) -> None:
        both = (confirmed("coordinates", "40.8, 14.3", "37.9755, 23.7215"),
                confirmed("country", "Italy", "Greece"))  # fmt: skip
        assert bench.opened(self.place(bench, *both, refused=[]))[0] == {}


class TestAMovedRecord:
    """D13: once the question about the new place is settled, the next reason speaks."""

    LATER = "2026-12-23T10:00:00+00:00"

    def settle(self, bench: Bench, *fields: str) -> None:
        opened, _ = bench.opened(referents=[moved()])
        said = [{**wd5_decision(f, "keep", "x", "x"), "site_id": SITE} for f in fields]
        found = attempt("period_start", value="-449", quote="The temple dates from 449 BC.")
        run = bench.earlier("wd5s/2026-12-22a", decisions=said, attempts=[found])
        HO._write_jsonl(run / C.CLASSIFIED_FILE, [{"site_id": SITE, "asked": list(opened),
                                                   "open": opened}])  # fmt: skip

    def test_a_later_review_of_the_new_place_is_asked(self, bench: Bench) -> None:
        old = attempt("period_start", value="-600", quote="The Agora was laid out in 600 BC.")
        bench.earlier("wd5r/pilot2", attempts=[old])
        self.settle(bench, *OF.REFERENT_FIELDS)
        bench.written(source_url="2026-12-21T09:00:00+00:00", name="2026-12-21T09:00:00+00:00")
        assert bench.opened(referents=[moved()])[0] == {}
        bad = {"status": "wrong", "detail": "x", "quote": "from 800 BC on"}
        later = {**review(2, period=bad, location=bad, site_type=bad), "read_at": self.LATER}
        opened, _ = bench.opened(later, referents=[moved()])
        assert set(opened) == {"coordinates", "period_start", "site_type", "country"}
        assert {o["why"] for o in opened.values()} == {"review-wrong"}
        # the quotes found since the move are the new place's
        assert [q["quote"] for q in opened["period_start"]["earlier"]] == [
            "The temple dates from 449 BC."
        ]

    def test_a_review_of_the_old_place_is_not(self, bench: Bench) -> None:
        self.settle(bench, *OF.REFERENT_FIELDS)
        bench.written(name="2026-12-22T09:00:00+00:00")
        bad = {"status": "wrong", "detail": "x", "quote": "from 800 BC on"}
        opened, skipped = bench.opened(review(period=bad), referents=[moved()])
        assert opened == {} and skipped["stale-finding:period_start"] == 1

    def test_an_empty_field_nobody_could_source_is_done(self, bench: Bench) -> None:
        bench.store(period_start=None)
        opened, _ = bench.opened(referents=[moved()])
        said = {**wd5_decision("period_start", "unresolved", None, None), "site_id": SITE}
        run = bench.earlier("wd5s/2026-12-22a", decisions=[said])
        HO._write_jsonl(run / C.CLASSIFIED_FILE, [{"site_id": SITE, "asked": list(opened),
                                                   "open": opened}])  # fmt: skip
        assert "period_start" not in bench.opened(referents=[moved()])[0]

    def test_the_old_places_type_does_not_keep_its_point(self, bench: Bench) -> None:
        bench.store(site_type="Road/avenue/trackway")
        line = bench.build(referents=[moved()])
        assert "coordinates" in line["asked"] and line["moved"] is True
        assert POP._read_jsonl(bench.out / OL.LEFT_FILE) == []


# ------------------------------------------------------------------------------ the list
class TestTheList:
    def test_it_names_every_shown_site_with_something_to_ask(self, bench: Bench) -> None:
        bench.store(period_start=None)
        rows, counts = OF.list_sites(bench.inputs())
        assert rows == [{"site_id": SITE, "reason": "period_start: empty"}]
        assert counts["fields"] == {"period_start:empty": 1}
        bench.store(period_start=None, scope_status="retired")
        assert OF.list_sites(bench.inputs())[0] == []

    def test_a_sample_is_a_seeded_draw(self, bench: Bench) -> None:
        others = [{"site_id": f"{n:08d}-0000-4000-8000-000000000000"} for n in range(9)]
        TestTheRun().stored(bench.out, *others, period_start=None)
        first, counts = OF.list_sites(bench.inputs(), sample=(4, 7))
        assert len(first) == counts["written"] == 4 and counts["sites"] == 10
        assert first == OF.list_sites(bench.inputs(), sample=(4, 7))[0]
        assert first != OF.list_sites(bench.inputs(), sample=(4, 8))[0]


# ------------------------------------------------------------------------------ the run
class TestTheRun_:
    def test_it_asks_all_open_and_flagged_fields_of_a_site_in_one_question(
        self, bench: Bench
    ) -> None:
        bench.store(period_start=None)
        line = bench.build(review(site_type={"status": "wrong", "detail": "a stoa"}))
        assert line["asked"] == ["period_start", "site_type"]
        assert line["aliases"] == ["Hephaisteion"]
        assert line["fields"]["country"]["evidence"] == {"spellings": ["Greece"]}
        run = json.loads((bench.out / R.RUN_FILE).read_text(encoding="utf-8"))
        assert (run["rule"], run["stage"], run["period_rule"]) == ("open-fields", "wd5s", "D136")
        assert run["listed"] == {SITE: "asked"}
        assert HO.export(bench.out, bench.root / "h0")["sites"] == 1
        assert HO.read_rounds(bench.out)[0]["period_rule"] == "D136"

    def test_a_site_that_cannot_be_asked_is_refused_by_name(self, bench: Bench) -> None:
        with pytest.raises(OF.OpenFieldsError, match=f"{SITE}: nothing open and nothing flagged"):
            bench.build()
        bench.store(period_start=None, scope_status="retired")
        with pytest.raises(OF.OpenFieldsError, match="retired"):
            bench.build()
        assert not (bench.out / R.RUN_FILE).exists()

    def test_a_run_lives_under_wd5s_and_is_built_once(self, bench: Bench) -> None:
        bench.store(period_start=None)
        good = bench.out
        bench.build()
        HO.export(good, bench.root / "h0")
        with pytest.raises(OF.OpenFieldsError, match="was asked already"):
            bench.build()
        for wrong in (bench.fields / "wd5s", bench.fields / "wd5s" / "write"):
            with pytest.raises(OF.OpenFieldsError, match="--out is"):
                OF.build(bench.root, wrong, listed={}, inputs=bench.inputs(), table=TABLE,
                         fields_dir=bench.fields, facts={})  # fmt: skip

    def test_the_older_builder_does_not_build_it(self, bench: Bench) -> None:
        with pytest.raises(POP.PopulationError, match="open_fields.py"):
            POP.build(bench.root, bench.out, table=TABLE, wd1={}, stage="wd5s", history={})

    def test_a_road_keeps_its_point_and_is_listed(self, bench: Bench) -> None:
        bench.store(period_start=None, site_type="Road")
        said = wd5_decision("coordinates", "unresolved", None, "37.9755, 23.7215")
        bench.earlier("wd5r/pilot2", decisions=[{**said, "site_id": SITE}])
        line = bench.build()
        assert line["asked"] == ["period_start"]
        [left] = POP._read_jsonl(bench.out / OL.LEFT_FILE)
        assert left["why"] == "unsourced-point" and left["stored"] == "37.9755, 23.7215"
        assert "the site type is Road" in left["reason"]
        assert OL.left_points(bench.out)[0]["state"] == OL.LEFT
        assert (SITE, "coordinates") in F.asked_cells(bench.out)

    def test_what_is_a_line_or_an_area(self) -> None:
        frames = (
            "archaeological site",
            "Kulturdenkmal",
            "World Heritage Site",
            "archaeological park",
        )

        def of(site_type: str, *labels: str, name: str = "X", own: bool = True) -> str | None:
            classes = [
                {"label": label, "kind": "generic" if label in frames else "site"}
                for label in labels
            ]
            entry = {"stored": site_type, "evidence": {"classes": classes}}
            line = {"name": name, "fields": {"site_type": entry}}
            return OF.no_one_point(line, trust_type=own)

        assert of("Wall") and of("Aqueduct") and of("Fort", "defense line")
        assert of("Natural formation", "historical region", "World Heritage Site")
        assert of("Reservoir/aqueduct/canal", name="Canal of the Pharaohs")
        assert of("Reservoir/aqueduct/canal", name="Basilica Cistern") is None
        for wall in ("Serpent's Wall", "Wat's Dyke", "Danubian Limes"):
            assert of("Earthwork", "archaeological site", name=wall), wall
        for ring in ("Goosehill Camp", "Road Castle", "Wallbury Ring"):
            assert of("Earthwork", "archaeological site", name=ring) is None, ring
        assert of("City/town/settlement", "archaeological park", "World Heritage Site") is None
        assert of("Temple", "temple", "valley") is None and of("Temple") is None
        # a class that only says somebody dug there does not make a frontier or a valley a point
        limes = ("Roman limes", "Kulturdenkmal", "archaeological site", "defense line")
        assert "Roman limes" in str(of("Fortification", *limes))
        assert of("Necropolis/tombs complex", "valley", "archaeological site")
        assert of("Ruin", "ancient city", "archaeological site") is None
        assert of("Ruin", "archaeological site") is None
        # the park around a dug city is its frame, a park alone is an area
        assert of("Ruin", "archaeological site", "national park") is None
        assert of("Ruin", "national park")
        # a type that is not the record's own decides nothing
        assert of("Road/avenue/trackway", "Greek temple", own=False) is None
        assert of("Temple", "Roman road", own=False)


# ------------------------------------------------------------------------------ the question
class TestTheQuestion:
    def prompt(self, bench: Bench, *reviews: Any, referents: Any = (), **stored: Any) -> str:
        bench.store(**stored)
        line = bench.build(*reviews, referents=referents)
        return HO.render_prompt(line, line["asked"], rule=WD5S, period_rule=R.D136)

    def test_it_shows_the_finding_the_names_and_the_earlier_quotes(self, bench: Bench) -> None:
        bench.earlier("wd5r/pilot2", attempts=[attempt("period_start", value="-449",
                                                       quote=BUILT["quote"])])  # fmt: skip
        bad = {"status": "wrong", "detail": "it says 800 BC", "quote": "from 800 BC on"}
        text = self.prompt(bench, review(period=bad))
        assert "- other names on record: Hephaisteion" in text
        assert "The finding (site review, round 0, read 2026-12-21): wrong: it says 800 BC" in text
        # a review quote stands in the review's own packet, which has no address
        assert '"quotes": [{"url": "https://...", "quote": "verbatim text"}], "reasoning"' in text
        assert 'our own text): "from 800 BC on"' in text and "REVIEW.jsonl" not in text
        assert f'{WIKI}: "{BUILT["quote"]}" - answered replace' in text
        assert "found the stored value wrong" in text

    def test_a_moved_record_shows_no_claim_and_no_link_of_the_old_place(self, bench: Bench) -> None:
        page = {"title": "Agora", "url": "https://x.org/agora", "type": "web", "domain": "x.org",
                "score": 0.9}  # fmt: skip
        links = [{"site_id": SITE, "links": [page]}]
        HO._write_jsonl(bench.out / POP.LINKS_FILE, links)
        text = self.prompt(bench, referents=[moved()])
        assert "this record was moved to another place" in text and "'Agora' (Q7)" in text
        assert "x.org/agora" not in text

    def test_the_period_question_follows_d136_and_offers_no_merged_type(self, bench: Bench) -> None:
        text = self.prompt(bench, period_start=None, site_type=None)
        assert "-1500 is written" in text and "Every epoch word dates the site" in text
        assert '"late la tene"' in text and "the phase the span begins with" in text
        check = AD.criteria("period_start", R.D136)
        assert "about 150 BC, so -500" in check and "the first phase counts" in check
        assert "A coarse period word gives no year" not in text  # D111's rule, which D136 lifted
        assert "D111" not in text
        assert "SE7060407233" not in text  # the point is not asked

    def test_an_older_round_keeps_the_text_it_was_asked(self) -> None:
        text = HO.TEXTS["recheck"].field_rules["period_start"]
        assert "Owner decision D111" in HO.period_rule_text(text, R.D111)
        assert "Owner decision D111" not in HO.period_rule_text(text, R.D136)
        assert HO.period_rule_text(text, None) == text

    def test_a_run_without_the_key_is_dated_under_d111(self, tmp_path: Path) -> None:
        R.write_run(tmp_path, R.RECHECK)
        assert R.run_period_rule(tmp_path) == R.D111
        assert R.run_period_rule(tmp_path / "nowhere") == R.D111
        run = {
            **json.loads((tmp_path / R.RUN_FILE).read_text(encoding="utf-8")),
            "period_rule": "D9",
        }
        (tmp_path / R.RUN_FILE).write_text(json.dumps(run), encoding="utf-8")
        with pytest.raises(R.RuleError, match="'D9'"):
            R.run_period_rule(tmp_path)

    def test_the_brief_records_under_the_role(self, bench: Bench) -> None:
        bench.store(period_start=None)
        bench.build()
        HO.export(bench.out, bench.root / "h0")
        text = HO.brief(bench.out, bench.root / "h0", "wd5s-r0-b0001")
        model = RO.role("field_researcher").model
        assert f"--model {model} --role field_researcher" in text
        assert "WebSearch" in text and "calls its value wrong or unclear" in text
        assert "no search-engine" not in text and "finding's page" not in text
        assert f"handoff.py wiki-text --run {HO._shown(bench.out)} --label <label>" in text


# ------------------------------------------------------------------------------ the cached article
class TestTheCachedArticle:
    """The cache was built before D13 moved some records: the old place's article is no source."""

    def cache(self, tmp: Path, *titles: str) -> W.WikiCache:
        rows = []
        (tmp / "wiki" / "en").mkdir(parents=True, exist_ok=True)
        for n, title in enumerate(titles):
            HO._write_json(tmp / "wiki" / "en" / f"{n}.json", {
                "lang": "en", "title": title, "resolved_title": title, "revid": n,
                "text": f"{title} is a place."})  # fmt: skip
            rows.append({"site_id": SITE, "lang": "en", "title": title, "file": f"en/{n}.json"})
        HO._write_jsonl(tmp / "wiki" / "INDEX.jsonl", rows)
        return W.WikiCache(tmp / "wiki")

    def test_a_moved_record_shows_only_the_article_it_names_now(
        self, bench: Bench, tmp_path: Path
    ) -> None:
        line = bench.build(referents=[moved()])
        assert line["enwiki"] == "Temple of Hephaestus"
        old = self.cache(tmp_path, "Beckfoot")
        assert AD.wiki_lead(SITE, old, line) is None
        text = HO.wiki_text(old, SITE, bench.out)
        assert "is a place" not in text and "wiki/Temple_of_Hephaestus" in text
        both = self.cache(tmp_path, "Beckfoot", "Temple of Hephaestus")
        lead = AD.wiki_lead(SITE, both, line)
        assert lead is not None and lead["title"] == "Temple of Hephaestus"
        assert "Beckfoot" not in HO.wiki_text(both, SITE, bench.out)

    def test_another_record_shows_what_is_cached(self, bench: Bench, tmp_path: Path) -> None:
        bench.store(period_start=None)
        line = bench.build()
        cache = self.cache(tmp_path, "Theseion")
        lead = AD.wiki_lead(SITE, cache, line)
        assert lead is not None and lead["title"] == "Theseion"
        assert "Theseion is a place." in HO.wiki_text(cache, SITE, bench.out)
        assert "Theseion is a place." in HO.wiki_text(cache, SITE, None)
        with pytest.raises(HO.HandoffStepError, match="is no site of"):
            HO.wiki_text(cache, "elsewhere", bench.out)


# ------------------------------------------------------------------------------ the answer
class TestTheAnswer:
    line = {
        "site_id": SITE, "name": "Newstead", "country": "England", "aliases": ["Trimontium"],
        "fields": {
            "coordinates": {"stored": "55.6, -2.69"},
            "period_start": {"stored": None},
            "site_type": {"stored": None, "evidence": {}},
            "source_url": {"stored": None},
            "country": {"stored": "England", "evidence": {"spellings": ["England", "Scotland"]}},
        },
    }  # fmt: skip

    def check(self, field: str, quote: str, url: str = "https://her.example.org/1",
              rule: R.Rule = WD5S, **answer: Any) -> Any:  # fmt: skip
        block = {"decision": "replace", "value": None, "quotes": [{"url": url, "quote": quote}],
                 "reasoning": "The register states it.", **answer}  # fmt: skip
        text = json.dumps({"fields": {field: block}})
        return A.check_shape(text, [field], self.line, rule, R.D136)[field]

    def test_an_epoch_word_is_the_edge_of_its_band_and_a_stated_year_wins(self) -> None:
        by_word = self.check("period_start", "An Iron Age settlement.", period_name="iron age")
        assert by_word.value == "-1500"
        foreign = self.check("period_start", "Siedlung der Eisenzeit.", period_name="iron age")
        assert foreign.value == "-1500"
        stated = self.check("period_start", "An Iron Age fort of 300 BC.", period_name="iron age")
        assert isinstance(stated, str) and "300" in stated
        dug = self.check(
            "period_start", "An Iron Age fort, dug in the 19th century.", period_name="iron age"
        )
        assert dug.value == "-1500"

    def test_the_country_is_named_by_the_quote(self) -> None:
        good = self.check("country", "Newstead lies in Scotland.", value="Scotland")
        assert good.value == "Scotland"
        assert "no quote names Scotland" in self.check(
            "country", "In the Borders.", value="Scotland"
        )
        assert "spellings" in self.check("country", "In Wales.", value="Wales")

    def test_openstreetmap_and_geonames_give_no_point(self) -> None:
        for url in ("https://www.openstreetmap.org/node/1", "https://www.geonames.org/2"):
            said = self.check("coordinates", "55.70, -2.80", url, value="55.70, -2.80")
            assert isinstance(said, str) and "no source of a point" in said

    def test_the_finished_lanes_keep_their_checks(self) -> None:
        quote = "A treasury of the archaic age."
        assert self.check("site_type", quote, value="Monument").value == "Monument"
        old = self.check("site_type", quote, rule=R.RECHECK, value="Monument")
        assert isinstance(old, str) and "Monument" in old


# ------------------------------------------------------------------------------ the re-check
class TestTheReCheck:
    finding = {"source": "site review, round 0", "text": "wrong: a stoa", "quotes": []}

    def cell(self, tmp_path: Path, rule: R.Rule, field: str = "period_start", **run: Any) -> Any:
        out = TAD.make_run(tmp_path, [TAD.dec(field=field)], TAD.A_ID)
        (out / R.RUN_FILE).unlink()
        R.write_run(out, rule, **run)
        lines = HO.read_classified(out)
        entry = {"why": "review-wrong", "finding": self.finding}
        lines[TAD.A_ID]["open"] = {field: entry}
        HO._write_jsonl(out / C.CLASSIFIED_FILE, list(lines.values()))
        AD.select(out, seed=1, wiki=None)
        return AD.read_cells(out / HO.ADV_DIR)[TAD.cell_of(TAD.A_ID, field)]

    def test_a_cell_carries_the_finding_and_the_runs_period_rule(self, tmp_path: Path) -> None:
        cell = self.cell(tmp_path, WD5S, period_rule=R.D136)
        assert cell["finding"] == self.finding and cell["period_rule"] == "D136"
        text = AD.render_prompt(cell)
        assert "The finding (site review, round 0): wrong: a stoa" in text
        assert "the edge of the band 1500 - 500 BC" in text and "D111" not in text

    def start_and_type(self, tmp_path: Path, state: str, kind: str = "Stone circle") -> Path:
        """An applied run: a start read as "prehistoric" beside the type of the same answer."""
        said = "This monument is prehistoric."
        quote = {"source": TAD.TH.WIKI, "quote": said, "outcome": "found"}
        start = {**TAD.dec(field="period_start"), "value": "-4500", "period_name": "prehistoric",
                 "quotes": [{**quote}]}  # fmt: skip
        typed = {**TAD.dec(field="site_type"), "value": kind, "quotes": [{**quote}]}
        out = TAD.make_run(tmp_path, [start, typed], TAD.A_ID)
        (out / R.RUN_FILE).unlink()
        R.write_run(out, WD5S, period_rule=R.D136)
        TAD.put_page(out, TAD.TH.WIKI, f"<p>{said}</p>")
        lines = HO.read_classified(out)
        entry = {"why": "empty", "finding": None}
        lines[TAD.A_ID].update(country="England", open={"period_start": entry, "site_type": entry})
        HO._write_jsonl(out / C.CLASSIFIED_FILE, list(lines.values()))
        AD.select(out, seed=1, wiki=None)
        verdicts = [
            {"cell": TAD.cell_of(TAD.A_ID, field), "round": 0, "answered_by": "b", "model": "m",
             "verdict": verdict, "reasoning": "because of the page", "problem": None, "quotes": []}
            for field, verdict in (("period_start", "confirm"), ("site_type", state))
        ]  # fmt: skip
        HO._write_jsonl(out / HO.ADV_DIR / AD.VERDICTS_FILE, verdicts)
        return out

    def test_a_cell_shows_the_word_and_what_it_was_read_with(self, tmp_path: Path) -> None:
        out = self.start_and_type(tmp_path, "confirm")
        cell = AD.read_cells(out / HO.ADV_DIR)[TAD.cell_of(TAD.A_ID, "period_start")]
        text = AD.render_prompt(cell)
        assert '- the period word: "prehistoric"' in text and "site type Stone circle" in text
        assert f"wiki-text --run {HO._shown(out)} --label" in text

    def test_a_start_falls_with_the_type_it_was_read_with(self, tmp_path: Path) -> None:
        for state, decision in (("confirm", "replace"), ("reject", "held")):
            (tmp_path / state).mkdir()
            out = self.start_and_type(tmp_path / state, state)
            AD.apply(out)
            rows = {d["field"]: d for d in HO._read_jsonl(out / HO.DECISIONS_FILE)}
            assert rows["period_start"]["decision"] == decision, state
        assert "it is -4501" in rows["period_start"]["reasoning"]
        assert rows["period_start"]["adversarial"]["original"]["value"] == "-4500"
        owner = HO._read_jsonl(out / HO.ADV_DIR / AD.OWNER_FILE)
        assert {row["field"] for row in owner} == {"period_start", "site_type"}

    def test_a_cell_of_a_wd5_run_is_the_one_it_was(self, tmp_path: Path) -> None:
        cell = self.cell(tmp_path, R.RECHECK)
        assert cell["period_rule"] == "D111" and "finding" not in cell and "rule" not in cell
        assert "Under owner decision D111" in AD.render_prompt(cell)

    def test_every_field_the_lane_asks_has_criteria(self) -> None:
        assert set(AD.CRITERIA) == set(C.ASKED_FIELDS)


# ------------------------------------------------------------------------------ the write plan
def opened(why: str = "review-wrong", quote: str | None = "a stoa") -> dict[str, Any]:
    finding = {"source": "site review, round 0", "text": "wrong: not a city",
               "quotes": [{"url": None, "file": "REVIEW.jsonl", "quote": quote}]
               if quote else []}  # fmt: skip
    return {"why": why, "wd1": None, "finding": None if why == "empty" else finding}


def cells(decisions: list[dict[str, Any]], row: dict[str, Any] | None = None, *,
          kinds: Any = None, check: Any = TP.AGREES, why: str = "review-wrong",
          journals: Any = None) -> list[Any]:  # fmt: skip
    return FP.site_cells(
        row or TP.live(), {"open": {d["field"]: opened(why) for d in decisions}},
        {d["field"]: d for d in decisions}, journals or {}, country_check=check, under=WD5S,
        kinds=kinds or {},
    )  # fmt: skip


def lies_in(country: str) -> Any:
    return lambda said, lat, lon: {"agrees": said == country, "polygon": [country]}


class TestTheWritePlan:
    def test_a_sourced_value_is_replaced_on_a_finding_which_is_in_the_journal(self) -> None:
        out = cells(
            [wd5_decision("site_type", "replace", "Temple", "City")], kinds={"site_type": "sourced"}
        )
        assert TP.written(out) == {"site_type": ("City", "Temple")}
        assert out[0].rule == "wd5s-replace"
        assert {"asked_because": "review-wrong", "finding": "wrong: not a city",
                "source": "site review, round 0"} in out[0].evidence  # fmt: skip
        [quoted] = [e for e in out[0].evidence if e.get("quote") == "a stoa"]
        assert quoted["source"] == "REVIEW.jsonl" and "url" not in quoted

    def test_a_field_the_question_did_not_ask_is_not_replaced(self) -> None:
        decision = wd5_decision("site_type", "replace", "Temple", "City")
        out = FP.site_cells(
            TP.live(), {"open": {}}, {}, {}, country_check=TP.AGREES, under=WD5S, kinds={}
        )
        assert out == []
        assert not FP._replaceable({"open": {}}, decision["field"], {}, WD5S)

    def test_a_value_nobody_could_source_stays_whoever_wrote_it(self) -> None:
        for kind in ("rule", "minimax", "sourced", None):
            out = cells(
                [wd5_decision("period_start", "unresolved", None, -700)],
                kinds={"period_start": kind}, journals={"period_start": [link("-800", "-700")]},
            )  # fmt: skip
            assert TP.written(out) == {} and [v.reason for v in out] == ["field-unresolved"]

    def test_an_empty_start_is_filled_with_its_label(self) -> None:
        row = TP.live(period_start=None, period_name="Undated")
        out = cells([wd5_decision("period_start", "replace", "-1500", None)], row, why="empty")
        assert TP.written(out) == {
            "period_start": (None, "-1500"),
            "period_name": ("Undated", "1500 - 500 BC"),
        }

    def test_a_country_and_a_point_are_written_together(self) -> None:
        both = [
            wd5_decision("coordinates", "replace", "36.5, 34.1", "35.1, 33.4"),
            wd5_decision("country", "replace", "Turkey", "Cyprus"),
        ]
        out = cells(both, check=lies_in("Turkey"))
        assert set(TP.written(out)) == {"lat", "lon", "geom", "country"}
        assert TP.written(out)["country"] == ("Cyprus", "Turkey")
        # the country alone would leave the point in the old one
        alone = cells([both[1]], check=lies_in("Cyprus"))
        assert TP.written(alone) == {} and alone[0].reason == "country-and-point"
        # the country is refused, so the point that lies in it is too
        other = cells(both, check=lies_in("Turkey"),
                      journals={"country": [link("Greece", "Malta")]})  # fmt: skip
        assert TP.written(other) == {}
        assert {v.reason for v in other} == {"journal-disagrees", "country-and-point"}

    def test_the_wave_and_the_step_run_as_lane_wd5s(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for module in (FP, MA, HO):
            monkeypatch.setattr(module, "REPO", tmp_path)
        run = tmp_path / "run"
        run.mkdir()
        R.write_run(run, WD5S, period_rule=R.D136)
        line = {"site_id": TP.SITE, "name": "Corycus", "asked": ["country", "site_type"],
                "period_name": {"stored": "1500 - 500 BC", "bucket_of_stored_start": "1500 - 500 BC"},
                "open": {"site_type": opened(), "country": opened()}}  # fmt: skip
        HO._write_jsonl(run / C.CLASSIFIED_FILE, [line])
        HO._write_jsonl(run / HO.DECISIONS_FILE, [
            wd5_decision("site_type", "replace", "Temple", "City"),
            wd5_decision("country", "replace", "Turkey", "Cyprus"),
        ])  # fmt: skip
        HO._write_json(run / HO.REASK_FILE, {"after_round": 0, "fields": {}})
        with pytest.raises(FP.PlanError):  # no write before the re-check was applied
            FP.build_wave(run, "2026-12-22a")
        pin_adversarial(run)
        FP.build_wave(run, "2026-12-22a")

        def reader(sql: str) -> list[dict[str, Any]]:
            return [] if "remediation_change_log" in sql else [TP.live()]

        step = FP.build_step("2026-12-22a", 1, reader=reader, country_check=lies_in("Turkey"),
                             frontend=FP.categorize_period, stage="wd5s")  # fmt: skip
        assert (step["cells"], step["sites_written"]) == (2, 1)


# ------------------------------------------------------------------------------ the lane, the lists
class TestTheLaneAndTheLists:
    def test_only_wd5s_may_write_the_country(self) -> None:
        lane = L.fields_lane("2026-12-22a", 1, "wd5s")
        assert lane.name == "fields-wd5s-2026-12-22a-s001"
        assert L.resolve_lane(lane.name) == lane
        assert lane.confidence == "one_source" and lane.cell("country").max_chars == 100
        assert "Undated" in lane.cell("period_name").allowed_new_values
        for stage in ("wd1", "wd3", "wd4", "wd5", "wd5x"):
            columns = [c.name for c in L.fields_lane("2026-12-22a", 1, stage).cells]
            assert "country" not in columns

    def test_the_final_list_reads_the_run_after_the_others(self, tmp_path: Path) -> None:
        for label in ("2026-12-22", "write"):
            (tmp_path / "fields" / "wd5s" / label).mkdir(parents=True)
        R.write_run(tmp_path / "fields" / "wd5s" / "2026-12-22", WD5S)
        assert F.field_run_names(tmp_path) == (*F.FIELD_RUNS, "wd5s/2026-12-22")
        assert F.FIELD_TOPIC["country"] == "field-country"


# ------------------------------------------------------------------------------ item 1
class TestTheEmptiedCell:
    def test_a_cell_a_two_source_lane_emptied_is_not_sourced(self) -> None:
        row = {**made_row("period_start", None, confidence="two_source"), "site_id": SITE}
        made = {(SITE, "period_start"): row}
        stored = {SITE: {"scope_status": None, "period_start": None}}
        assert POP.column_kind("period_start", stored[SITE], made, SITE) is None
        POP.check_listed({SITE: "undated"}, stored)

    def test_a_value_a_two_source_lane_wrote_still_is(self) -> None:
        row = {**made_row("period_start", -449, confidence="two_source"), "site_id": SITE}
        stored = {"scope_status": None, "period_start": -449}
        assert POP.column_kind("period_start", stored, {(SITE, "period_start"): row}, SITE) == (
            POP.SOURCED
        )


def test_the_stamp_of_a_new_answer_is_the_roles_model() -> None:
    assert HO.RULE_ROLE["open-fields"] == "field_researcher"
    assert RO.role("field_researcher").model in OH.NEW_ANSWER_MODELS
