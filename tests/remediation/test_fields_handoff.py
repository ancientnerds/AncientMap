"""WD1's Opus handoff (`scripts/remediation/fields/handoff.py`): export, brief, check, import.

Offline: the quoted pages come from an `httpx.MockTransport`, the Wikipedia API from a census
`Fetcher` over one. What is pinned: one question per flagged site with exactly its flagged fields; a
prompt changed after the export is refused; a field counts only with every quote found; a re-ask
goes to a new agent with the fields still open; after the last round a clearable field is cleared
and a point is held.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

import opus_handoff as OH  # noqa: E402
from census.fetch import Fetcher  # noqa: E402
from fields import classify as C  # noqa: E402
from fields import handoff as HO  # noqa: E402

A_ID = "0025b0ba-fd74-4c08-96e3-acc17956aa44"
B_ID = "786cada5-1feb-4c5c-9e79-b8ffdf8aacc6"
WIKI = "https://en.wikipedia.org/wiki/Temple_of_Hephaestus"
REGISTER = "https://www.odysseus.culture.gr/h/2/eh255.jsp?obj_id=912"
PAGES = {
    WIKI: "<html><body><p>The Temple of Hephaestus was built in 449 BC. It is a Doric temple."
    "</p><p>37.9755°N 23.7215°E</p></body></html>",
    REGISTER: "<html><body><p>Hephaisteion, a temple of the 5th century BC.</p>"
    "<p>37.9756, 23.7214</p></body></html>",
}


def status(value: Any, state: str = C.MISSING, **evidence: Any) -> dict[str, Any]:
    return {"status": state, "reason": "no dated start", "stored": value, "evidence": evidence,
            "flags": []}  # fmt: skip


def classified_line(site_id: str, name: str, country: str, asked: list[str]) -> dict[str, Any]:
    return {
        "site_id": site_id,
        "name": name,
        "country": country,
        "qid": "Q1",
        "enwiki": name,
        "scope_status": None,
        "identity": {"doubt": False, "containers": []},
        "period_name": {"stored": "500 BC - 1 AD", "bucket_of_stored_start": "500 BC - 1 AD"},
        "period_end": None,
        "fields": {
            "coordinates": status("37.9755, 23.7215", C.CONFIRMED, witnesses=[]),
            "period_start": status(-449, dates=[]),
            "site_type": status("Temple", C.CONFIRMED, classes=[]),
            "source_url": status(
                WIKI, C.CONFIRMED, kind="wikipedia", lang="en", resolved_title=name
            ),  # fmt: skip
        },
        "asked": asked,
    }


@pytest.fixture
def run(tmp_path: Path) -> Path:
    out = tmp_path / "run"
    out.mkdir()
    lines = [
        classified_line(A_ID, "Temple of Hephaestus", "Greece", ["period_start"]),
        classified_line(B_ID, "Nea Paphos", "Cyprus", []),
    ]
    (out / C.CLASSIFIED_FILE).write_text(
        "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
    )
    return out


def pages_client() -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in PAGES:
            return httpx.Response(200, headers={"Content-Type": "text/html; charset=utf-8"},
                                  content=PAGES[url].encode("utf-8"))  # fmt: skip
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True)


def api(tmp_path: Path) -> Fetcher:
    def handle(request: httpx.Request) -> httpx.Response:
        title = dict(request.url.params)["titles"]
        page = {"title": title, "pageprops": {"wikibase_item": "Q1"}}
        return httpx.Response(200, json={"query": {"pages": [page]}})

    return Fetcher(tmp_path / "api", workers=1, transport=httpx.MockTransport(handle))


def answer(**fields: Any) -> str:
    return json.dumps({"fields": fields})


KEEP = {
    "decision": "keep",
    "value": "-449",
    "quotes": [
        {"url": WIKI, "quote": "The Temple of Hephaestus was built in 449 BC."},
        {"url": REGISTER, "quote": "a temple of the 5th century BC"},
    ],
    "reasoning": "Both date the temple to the mid-5th century BC.",
}


def record(handoff: Path, batch: str, label: str, text: str) -> None:
    OH.write_answer(handoff, model=OH.OPUS_MODEL, batch_id=batch, stage=HO.STAGE, label=label, text=text,
                    answered_by=batch)  # fmt: skip


class TestTheExport:
    def test_one_question_per_flagged_site_with_its_fields(self, run: Path, tmp_path: Path) -> None:
        result = HO.export(run, tmp_path / "h-r0")
        assert result == {"round": 0, "handoff": result["handoff"], "sites": 1, "fields": 1,
                          "batches": 1}  # fmt: skip
        manifest = OH.manifest(tmp_path / "h-r0")
        assert [(m["batch_id"], m["label"], m["field"]) for m in manifest] == [
            ("wd1-r0-b0001", A_ID, "period_start")
        ]
        prompt = (tmp_path / "h-r0" / manifest[0]["prompt_path"]).read_text(encoding="utf-8")
        assert "### period_start" in prompt and "### site_type" not in prompt
        assert "Temple of Hephaestus" in prompt and '"period_start"' in prompt
        with pytest.raises(HO.HandoffStepError, match="already"):
            HO.export(run, tmp_path / "h-r0b")

    def test_a_round_needs_a_directory_of_its_own(self, run: Path, tmp_path: Path) -> None:
        (tmp_path / "busy").mkdir()
        (tmp_path / "busy" / "x").write_text("x", encoding="utf-8")
        with pytest.raises(HO.HandoffStepError, match="is not empty"):
            HO.export(run, tmp_path / "busy")

    def two_asked(self, tmp_path: Path, name: str) -> Path:
        out = tmp_path / name
        out.mkdir()
        lines = [
            classified_line(A_ID, "Temple of Hephaestus", "Greece", ["period_start"]),
            classified_line(B_ID, "Nea Paphos", "Cyprus", ["site_type"]),
        ]
        (out / C.CLASSIFIED_FILE).write_text(
            "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8"
        )
        return out

    def test_a_cut_asks_the_named_sites_and_the_run_keeps_the_rest(self, tmp_path: Path) -> None:
        """The owner's cut of 2026-10-04: 18 batches for the 144 live sites whose period cell is
        empty, out of a run that holds 2,636. The cut belongs to the round, not to the population:
        the run keeps every site it classified, and the round's own record lists the questions it
        asked, so what was left out is visible without a second list of ids."""
        whole = self.two_asked(tmp_path, "whole")
        assert HO.export(whole, tmp_path / "h-all")["sites"] == 2
        cut = self.two_asked(tmp_path, "cut")
        result = HO.export(cut, tmp_path / "h-cut", sites=frozenset({A_ID}))
        assert result["sites"] == 1 and result["fields"] == 1 and result["batches"] == 1
        assert [m["label"] for m in OH.manifest(tmp_path / "h-cut")] == [A_ID]
        assert sorted(HO.read_classified(cut)) == sorted([A_ID, B_ID])

    def test_a_cut_names_what_it_cannot_ask(self, run: Path, tmp_path: Path) -> None:
        """Nothing is dropped silently: a site the run does not hold, and a site it holds with
        nothing open, are both refusals that name the site - a cut file that drifted would
        otherwise export fewer batches than it claims without a word."""
        with pytest.raises(HO.HandoffStepError, match="'nowhere-1'"):
            HO.export(run, tmp_path / "h-unknown", sites=frozenset({"nowhere-1"}))
        with pytest.raises(HO.HandoffStepError, match="nothing open"):
            HO.export(run, tmp_path / "h-silent", sites=frozenset({B_ID}))
        with pytest.raises(HO.HandoffStepError, match="names no site"):
            HO.export(run, tmp_path / "h-empty", sites=frozenset())
        assert not (run / HO.ROUNDS_FILE).exists()  # a refused cut exports no round

    def test_the_batch_size_is_an_explicit_recorded_parameter_of_twelve_by_default(
        self, run: Path, tmp_path: Path
    ) -> None:
        assert HO.BATCH_SIZE == 12 and HO.LEGACY_BATCH_SIZE == 8
        HO.export(run, tmp_path / "h-r0")
        assert HO.read_rounds(run)[0]["batch_size"] == 12

    def test_a_named_size_cuts_the_batches_and_is_recorded(self, run: Path, tmp_path: Path) -> None:
        classified = {f"s{i}": {"country": "Peru", "name": f"n{i:02d}"} for i in range(5)}
        cut = HO.batches(list(classified), classified, 0, size=2)
        assert [len(labels) for _, labels in cut] == [2, 2, 1]
        for size in (0, -1, True):
            with pytest.raises(HO.HandoffStepError, match="not a count of 1 or more"):
                HO.batches(list(classified), classified, 0, size=size)
        HO.export(run, tmp_path / "h-r0", batch_size=1)
        assert HO.read_rounds(run)[0]["batch_size"] == 1

    def test_a_re_ask_keeps_the_size_of_round_zero(self, run: Path, tmp_path: Path) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff, batch_size=3)
        invented = {**KEEP, "quotes": [KEEP["quotes"][0],
                                       {"url": REGISTER, "quote": "built by Pericles in 449 BC"}]}  # fmt: skip
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=invented))
        HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)
        HO.export_reask(run, tmp_path / "h-r1")
        assert [r["batch_size"] for r in HO.read_rounds(run)] == [3, 3]

    def test_a_round_exported_before_the_size_was_recorded_is_re_asked_in_eights(
        self, run: Path, tmp_path: Path
    ) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        rounds = [{k: v for k, v in r.items() if k != "batch_size"} for r in HO.read_rounds(run)]
        HO._write_jsonl(run / HO.ROUNDS_FILE, rounds)
        invented = {**KEEP, "quotes": [KEEP["quotes"][0],
                                       {"url": REGISTER, "quote": "built by Pericles in 449 BC"}]}  # fmt: skip
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=invented))
        HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)
        HO.export_reask(run, tmp_path / "h-r1")
        assert HO.read_rounds(run)[1]["batch_size"] == HO.LEGACY_BATCH_SIZE

    def test_batches_follow_country_and_name(self) -> None:
        classified = {
            f"s{i}": {"country": country, "name": name}
            for i, (country, name) in enumerate([("Peru", "b"), ("Greece", "z"), ("Greece", "a")])
        }
        batches = HO.batches(list(classified), classified, 1)
        assert batches == [("wd1-r1-b0001", ["s2", "s1", "s0"])]

    def test_the_prompt_is_a_pure_function_of_the_line(self, run: Path) -> None:
        line = HO.read_classified(run)[A_ID]
        assert HO.render_prompt(line, ["period_start"]) == HO.render_prompt(line, ["period_start"])
        with pytest.raises(HO.HandoffStepError, match="at least one field"):
            HO.render_prompt(line, [])

    def test_a_flag_and_an_empty_field_are_shown(self, run: Path) -> None:
        line = HO.read_classified(run)[A_ID]
        line["fields"]["site_type"]["flags"] = ["acceptance stage 1: judged WRONG: a stoa"]
        line["fields"]["source_url"]["stored"] = None
        prompt = HO.render_prompt(line, ["site_type", "source_url"])
        assert "An earlier reading found this field wrong" in prompt
        assert "  - acceptance stage 1: judged WRONG: a stoa" in prompt
        assert prompt.count("The field is empty, so keep is no answer") == 1
        stacked = HO.read_classified(run)[A_ID]
        stacked["fields"]["coordinates"]["evidence"]["stacked"] = 3
        shown = HO.render_prompt(stacked, ["coordinates"])
        assert "3 other site(s) of the database hold exactly the stored point" in shown

    def test_the_brief_names_the_model_that_answers(self, run: Path, tmp_path: Path) -> None:
        """The recording command in the brief is where the stamp comes from: the prompt never names
        a model. A brief that names one the lane does not run writes a false provenance into the
        journal - measured 2026-10-04, round 1 of WD3 lost eight answers to an invented stamp
        ("wrong model", 0 of 91 counted), and a WD4 run whose agents run on MiniMax would be told to
        record `claude-sonnet-5-5`. So the model is chosen at export, stored in the round's record
        and named by every brief of that round; the default stays what each rule names."""
        HO.export(run, tmp_path / "h-r0", model="claude-haiku-5-5")
        text = HO.brief(run, tmp_path / "h-r0", "wd1-r0-b0001")
        assert "--model claude-haiku-5-5" in text
        assert "claude-sonnet-5-5" not in text
        assert "Sonnet researcher" not in text  # the role must not claim another model either
        record = HO._round_of(run, tmp_path / "h-r0")
        assert record["model"] == "claude-haiku-5-5"

    def test_a_model_no_answer_may_carry_is_refused(self, run: Path, tmp_path: Path) -> None:
        with pytest.raises(HO.HandoffStepError, match="not one of"):
            HO.export(run, tmp_path / "h-r0", model="gpt-9")

    def test_a_new_round_is_not_asked_of_minimax(self, run: Path, tmp_path: Path) -> None:
        """D6 (2026-10-08): the recorded MiniMax answers stay readable, but a round exported now
        records Claude's; the brief would tell the agent a model the recorder refuses."""
        with pytest.raises(HO.HandoffStepError, match="not one of"):
            HO.export(run, tmp_path / "h-r0", model="MiniMax-M3.1-Flash-Preview")

    def test_the_default_model_is_the_one_the_rule_names(self, run: Path, tmp_path: Path) -> None:
        HO.export(run, tmp_path / "h-r0")
        # WD1's brief asks the agent to name what it runs as: Opus 5.6 since owner decision D159
        assert HO.brief(run, tmp_path / "h-r0", "wd1-r0-b0001").count("claude-opus-5-6") >= 1

    def test_the_brief_names_the_batch_s_own_files(self, run: Path, tmp_path: Path) -> None:
        HO.export(run, tmp_path / "h-r0")
        text = HO.brief(run, tmp_path / "h-r0", "wd1-r0-b0001")
        assert "h-r0-scratch/wd1-r0-b0001/<label>.json" in text
        assert "--answered-by wd1-r0-b0001" in text and "check-answer" in text
        assert (
            "--model <the model id you run as: claude-opus-5-6>" in text
        )  # an agent names the model it runs as (owner decision 2026-10-01)
        with pytest.raises(HO.HandoffStepError, match="is no batch"):
            HO.brief(run, tmp_path / "h-r0", "wd1-r0-b0009")


class TestCheckAnswer:
    def test_shape_problems_are_named_per_field(self, run: Path, tmp_path: Path) -> None:
        HO.export(run, tmp_path / "h-r0")
        good = HO.check_answer(
            run, tmp_path / "h-r0", "wd1-r0-b0001", A_ID, answer(period_start=KEEP)
        )
        assert good == {"ok": True, "problems": {}}
        wrong = HO.check_answer(run, tmp_path / "h-r0", "wd1-r0-b0001", A_ID,
                                answer(period_start={**KEEP, "value": "-900"}))  # fmt: skip
        assert not wrong["ok"] and "that is replace" in wrong["problems"]["period_start"]
        broken = HO.check_answer(run, tmp_path / "h-r0", "wd1-r0-b0001", A_ID, "not json")
        assert "answer" in broken["problems"]


class TestTheImport:
    def test_a_found_answer_counts_and_is_decided(self, run: Path, tmp_path: Path) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=KEEP))
        result = HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)
        assert result["counted"] == 1 and result["waiting_sites"] == 0
        decision = HO._read_jsonl(run / HO.DECISIONS_FILE)[0]
        assert decision["decision"] == "keep" and decision["via"] == HO.COUNTED
        assert {q["outcome"] for q in decision["quotes"]} == {"found"}

    def test_a_quote_not_on_its_page_is_asked_again(self, run: Path, tmp_path: Path) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        invented = {**KEEP, "quotes": [KEEP["quotes"][0],
                                       {"url": REGISTER, "quote": "built by Pericles in 449 BC"}]}  # fmt: skip
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=invented))
        result = HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)
        assert result["counted"] == 0 and result["waiting_fields"] == 1
        assert result["not_counted"] == {"quote not found": 1}
        reask = HO.export_reask(run, tmp_path / "h-r1")
        assert reask["round"] == 1 and reask["sites"] == 1
        assert OH.manifest(tmp_path / "h-r1")[0]["batch_id"] == "wd1-r1-b0001"

    def test_an_edited_prompt_is_refused_at_import(self, run: Path, tmp_path: Path) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=KEEP))
        lines = HO.read_classified(run)
        lines[A_ID]["name"] = "Hephaisteion"
        (run / C.CLASSIFIED_FILE).write_text(
            "".join(json.dumps(v) + "\n" for v in lines.values()), encoding="utf-8"
        )
        with pytest.raises(HO.HandoffStepError, match="not this question's"):
            HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)

    def test_nothing_is_imported_before_every_answer_is_in(self, run: Path, tmp_path: Path) -> None:
        HO.export(run, tmp_path / "h-r0")
        with pytest.raises(HO.HandoffStepError, match="1 missing"):
            HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)

    def test_an_unanswered_question_waits_for_the_re_ask_when_asked_to(
        self, run: Path, tmp_path: Path
    ) -> None:
        HO.export(run, tmp_path / "h-r0")
        result = HO.import_rounds(
            run, client=pages_client(), net=api(tmp_path), pace=0, unanswered_again=True
        )
        assert result["not_counted"] == {"not answered": 1} and result["waiting_sites"] == 1
        assert HO._read_jsonl(run / HO.DECISIONS_FILE) == []
        assert HO.export_reask(run, tmp_path / "h-r1")["sites"] == 1
        record(tmp_path / "h-r1", "wd1-r1-b0001", A_ID, answer(period_start=KEEP))
        result = HO.import_rounds(
            run, client=pages_client(), net=api(tmp_path), pace=0, unanswered_again=True
        )
        assert result["counted"] == 1 and result["waiting_sites"] == 0

    def test_a_malformed_answer_refuses_the_import_with_the_flag_too(
        self, run: Path, tmp_path: Path
    ) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=KEEP))
        (next(handoff.rglob("*.answer.json"))).write_text("{", encoding="utf-8")
        with pytest.raises(HO.HandoffStepError, match="1 malformed"):
            HO.import_rounds(
                run, client=pages_client(), net=api(tmp_path), pace=0, unanswered_again=True
            )

    def test_after_the_last_round_a_field_is_cleared_and_a_point_held(
        self, run: Path, tmp_path: Path
    ) -> None:
        lines = HO.read_classified(run)
        lines[A_ID]["asked"] = ["coordinates", "period_start"]
        (run / C.CLASSIFIED_FILE).write_text(
            "".join(json.dumps(v) + "\n" for v in lines.values()), encoding="utf-8"
        )
        bad = answer(coordinates={"decision": "keep", "value": "37.9755, 23.7215", "quotes": [],
                                  "reasoning": "x"},
                     period_start={**KEEP, "value": "-900"})  # fmt: skip
        HO.export(run, tmp_path / "h-r0")
        for number in range(HO.MAX_ROUND + 1):
            handoff = tmp_path / f"h-r{number}"
            if number:
                HO.export_reask(run, handoff)
            record(handoff, f"wd1-r{number}-b0001", A_ID, bad)
            HO.import_rounds(run, client=pages_client(), net=api(tmp_path), pace=0)
        decisions = {d["field"]: d for d in HO._read_jsonl(run / HO.DECISIONS_FILE)}
        assert decisions["coordinates"]["decision"] == "unresolved"
        assert decisions["period_start"]["decision"] == "clear"
        assert {d["via"] for d in decisions.values()} == {HO.EXHAUSTED}
        with pytest.raises(HO.HandoffStepError, match="nothing to ask again"):
            HO.export_reask(run, tmp_path / "h-r3")

    def test_a_source_url_value_must_be_a_served_article_of_its_own(
        self, run: Path, tmp_path: Path
    ) -> None:
        pages = tmp_path / "pages"
        pages.mkdir()
        from opus_audit import quotes as Q

        Q.store_page(pages, WIKI, status=200, final_url=WIKI, content_type="text/html",
                     body=b"x", error="", fetched_at="t")  # fmt: skip
        assert HO.value_page(WIKI, pages, api(tmp_path))["problem"] is None
        Q.store_page(pages, REGISTER, status=200, final_url="https://www.odysseus.culture.gr/",
                     body=b"x", content_type="text/html", error="", fetched_at="t")  # fmt: skip
        assert "redirects to" in str(HO.value_page(REGISTER, pages, None)["problem"])

        def redirecting(request: httpx.Request) -> httpx.Response:
            title = dict(request.url.params)["titles"]
            return httpx.Response(200, json={"query": {
                "redirects": [{"from": title, "to": "Hephaisteion"}],
                "pages": [{"title": "Hephaisteion"}]}})  # fmt: skip

        net = Fetcher(tmp_path / "api2", workers=1, transport=httpx.MockTransport(redirecting))
        assert "is a redirect" in str(HO.value_page(WIKI, pages, net)["problem"])


# ------------------------------------------------------------------------------ the review's fixes
def flaky_client(plans: dict[str, list[Any]]) -> httpx.Client:
    """The quoted pages, each URL's first answers given in order: an HTTP status, or "error" (the
    connection fails). After its plan a URL is served as `pages_client` serves it."""

    def handle(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        plan = plans.get(url)
        step = plan.pop(0) if plan else "ok"
        if step == "error":
            raise httpx.ConnectError("reset", request=request)
        if step != "ok":
            return httpx.Response(step)
        if url in PAGES:
            return httpx.Response(200, headers={"Content-Type": "text/html; charset=utf-8"},
                                  content=PAGES[url].encode("utf-8"))  # fmt: skip
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True)


INVENTED = {**KEEP, "quotes": [KEEP["quotes"][0],
                               {"url": REGISTER, "quote": "built by Pericles in 449 BC"}]}  # fmt: skip


def rounds_of(run: Path, tmp_path: Path, answers: list[str], client: httpx.Client) -> None:
    """Export, answer and import round after round, one answer text per round."""
    for number, text in enumerate(answers):
        handoff = tmp_path / f"h-r{number}"
        if number == 0:
            HO.export(run, handoff)
        else:
            HO.export_reask(run, handoff)
        record(handoff, f"wd1-r{number}-b0001", A_ID, text)
        HO.import_rounds(run, client=client, net=api(tmp_path), pace=0)


class TestAFetchThatFailed:
    def test_a_transient_failure_is_fetched_again_before_the_next_import(
        self, run: Path, tmp_path: Path
    ) -> None:
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=KEEP))
        client = flaky_client({REGISTER: ["error"], WIKI: [503]})
        first = HO.import_rounds(run, client=client, net=api(tmp_path), pace=0)
        assert first["counted"] == 0 and first["waiting_fields"] == 1
        second = HO.import_rounds(run, client=client, net=api(tmp_path), pace=0)
        assert second["refetched"] == 2
        assert second["counted"] == 1 and second["waiting_fields"] == 0

    def test_a_refusal_is_not_fetched_again(self, run: Path, tmp_path: Path) -> None:
        # Historic England answers 403 whatever the hour: the refusal is the record
        handoff = tmp_path / "h-r0"
        HO.export(run, handoff)
        record(handoff, "wd1-r0-b0001", A_ID, answer(period_start=KEEP))
        client = flaky_client({REGISTER: [403, 403]})
        HO.import_rounds(run, client=client, net=api(tmp_path), pace=0)
        again = HO.import_rounds(run, client=client, net=api(tmp_path), pace=0)
        assert again["refetched"] == 0 and again["counted"] == 0

    def test_an_earlier_answer_that_counts_once_its_page_is_read_decides(
        self, run: Path, tmp_path: Path
    ) -> None:
        # round 0 failed only on a dropped connection and was asked again; at round 1's import the
        # page is read, and round 0's answer counts - round 1's invented quote does not
        client = flaky_client({REGISTER: ["error"]})
        rounds_of(run, tmp_path, [answer(period_start=KEEP), answer(period_start=INVENTED)],
                  client)  # fmt: skip
        decision = HO._read_jsonl(run / HO.DECISIONS_FILE)[0]
        assert decision["via"] == HO.COUNTED and decision["round"] == 0

    def test_when_two_rounds_count_the_latest_decides(self, run: Path, tmp_path: Path) -> None:
        client = flaky_client({REGISTER: ["error"]})
        later = {**KEEP, "value": "-450"}
        rounds_of(run, tmp_path, [answer(period_start=KEEP), answer(period_start=later)], client)
        decision = HO._read_jsonl(run / HO.DECISIONS_FILE)[0]
        assert decision["round"] == 1 and decision["value"] == "-450"
        assert decision["counted_rounds"] == [0, 1]

    def test_an_answer_that_counted_must_still_count(self, run: Path) -> None:
        # a found quote's page is never fetched again: a counted answer that stops counting means
        # the kept pages or the answers changed under the run
        classified = HO.read_classified(run)
        base = {"site_id": A_ID, "field": "period_start", "answered_by": "b", "quotes": [],
                "answer": {"decision": "clear", "value": None, "reasoning": "x"},
                "reason": "quote not found: x", "unreadable": False, "value_page": None}  # fmt: skip
        with pytest.raises(HO.HandoffStepError, match="no longer counts"):
            HO._decide([{**base, "round": 0, "counted": False}], classified,
                       counted_before={(0, A_ID, "period_start")})  # fmt: skip

    def test_a_re_ask_never_names_a_field_with_a_counted_answer(
        self, run: Path, tmp_path: Path
    ) -> None:
        rounds_of(run, tmp_path, [answer(period_start=KEEP)], pages_client())
        HO._write_json(run / HO.REASK_FILE, {"after_round": 0, "fields": {A_ID: ["period_start"]}})
        with pytest.raises(HO.HandoffStepError, match="counted answer"):
            HO.export_reask(run, tmp_path / "h-r1")

    def test_a_field_whose_pages_cannot_be_read_is_held_not_cleared(
        self, run: Path, tmp_path: Path
    ) -> None:
        client = flaky_client({REGISTER: [403]})
        rounds_of(run, tmp_path, [answer(period_start=KEEP)] * (HO.MAX_ROUND + 1), client)
        decision = HO._read_jsonl(run / HO.DECISIONS_FILE)[0]
        assert decision["decision"] == HO.HELD and decision["via"] == HO.EXHAUSTED
        assert "fetch failed" in decision["reasoning"]

    def test_a_quote_that_is_not_there_still_clears(self, run: Path, tmp_path: Path) -> None:
        # the register refuses the checker, but the Wikipedia quote is invented: a refuted answer
        client = flaky_client({REGISTER: [403]})
        refuted = {**KEEP, "quotes": [{"url": WIKI, "quote": "built by Pericles in 449 BC"},
                                      KEEP["quotes"][1]]}  # fmt: skip
        rounds_of(run, tmp_path, [answer(period_start=refuted)] * (HO.MAX_ROUND + 1), client)
        decision = HO._read_jsonl(run / HO.DECISIONS_FILE)[0]
        assert decision["decision"] == "clear" and decision["via"] == HO.EXHAUSTED


class TestTheReAsk:
    def test_a_re_ask_says_why_the_earlier_answer_did_not_count(
        self, run: Path, tmp_path: Path
    ) -> None:
        client = pages_client()
        rounds_of(run, tmp_path, [answer(period_start=INVENTED)], client)
        HO.export_reask(run, tmp_path / "h-r1")
        manifest = OH.manifest(tmp_path / "h-r1")
        prompt = (tmp_path / "h-r1" / manifest[0]["prompt_path"]).read_text(encoding="utf-8")
        assert "An earlier answer to this field did not count" in prompt
        assert f"quote not found: {REGISTER}" in prompt
        # the import renders the re-ask's prompt again from the round's own record
        record(tmp_path / "h-r1", "wd1-r1-b0001", A_ID, answer(period_start=KEEP))
        assert HO.import_rounds(run, client=client, net=api(tmp_path), pace=0)["counted"] == 1


class TestTheValuePage:
    def test_a_value_is_fetched_itself_however_its_quotes_spell_it(
        self, run: Path, tmp_path: Path
    ) -> None:
        # the quote cites the page with its title unencoded, the value is percent-encoded: two
        # keys of the page cache - the value's own page is fetched too, and the answer counts
        value = "https://de.wikipedia.org/wiki/Hephaisteion_%C3%84"
        PAGES[value] = (
            "<html><body><p>Das Hephaisteion ist der Tempel des Hephaestus.</p></body></html>"
        )
        lines = HO.read_classified(run)
        lines[A_ID]["asked"] = ["source_url"]
        (run / C.CLASSIFIED_FILE).write_text(
            "".join(json.dumps(v) + "\n" for v in lines.values()), encoding="utf-8"
        )
        replace = {
            "decision": "replace",
            "value": value,
            "quotes": [
                {"url": "https://de.wikipedia.org/wiki/Hephaisteion_Ä",
                 "quote": "Das Hephaisteion ist der Tempel des Hephaestus."},
                {"url": REGISTER, "quote": "Hephaisteion, a temple of the 5th century BC."},
            ],
            "reasoning": "The German article is about this temple.",
        }  # fmt: skip
        try:
            rounds_of(run, tmp_path, [answer(source_url=replace)], pages_client())
        finally:
            del PAGES[value]
        decision = HO._read_jsonl(run / HO.DECISIONS_FILE)[0]
        assert decision["via"] == HO.COUNTED and decision["value"] == value
        assert decision["value_page"]["wikibase_item"] == "Q1"

    def test_a_source_url_value_carries_the_item_its_article_names(self, tmp_path: Path) -> None:
        from opus_audit import quotes as Q

        pages = tmp_path / "pages"
        Q.store_page(pages, WIKI, status=200, final_url=WIKI, content_type="text/html",
                     body=b"x", error="", fetched_at="t")  # fmt: skip
        page = HO.value_page(WIKI, pages, api(tmp_path))
        assert page["problem"] is None and page["wikibase_item"] == "Q1"
        Q.store_page(pages, REGISTER, status=403, final_url=REGISTER, content_type="text/html",
                     body=b"", error="", fetched_at="t")  # fmt: skip
        refused = HO.value_page(REGISTER, pages, None)
        assert refused["unreadable"] and "not served" in refused["problem"]


class TestThePilot:
    def write(self, run: Path, rows: list[tuple[str, str, str, str]]) -> None:
        """`rows`: (site_id, country, decision, via) - one decided field each."""
        run.mkdir(parents=True, exist_ok=True)
        sites = {sid: classified_line(sid, sid, country, ["period_start"])
                 for sid, country, _, _ in rows}  # fmt: skip
        (run / C.CLASSIFIED_FILE).write_text(
            "".join(json.dumps(line) + "\n" for line in sites.values()), encoding="utf-8"
        )
        decisions = [{"site_id": sid, "field": "period_start", "decision": d, "via": via}
                     for sid, _, d, via in rows]  # fmt: skip
        HO._write_jsonl(run / HO.DECISIONS_FILE, decisions)
        HO._write_json(run / HO.REASK_FILE, {"after_round": 2, "fields": {}})

    def test_the_pilot_passes_under_both_rates(self, tmp_path: Path) -> None:
        rows = [(f"e{i}", "England", "keep", HO.COUNTED) for i in range(19)]
        rows += [("e19", "England", "clear", HO.EXHAUSTED)]
        rows += [("e20", "England", HO.HELD, HO.EXHAUSTED)]
        self.write(tmp_path / "p", rows)
        report = HO.pilot_report(tmp_path / "p")
        assert report["verdict"] == "PASS"
        assert report["countries"]["England"] == {"fields": 21, "exhausted_clear": 1,
                                                  "exhausted_held": 1, "clear_rate": 0.048}  # fmt: skip

    def test_a_country_above_its_rate_stops_the_part(self, tmp_path: Path) -> None:
        rows = [(f"g{i}", "Greece", "keep", HO.COUNTED) for i in range(60)]
        rows += [(f"e{i}", "England", "keep", HO.COUNTED) for i in range(7)]
        rows += [(f"x{i}", "England", "clear", HO.EXHAUSTED) for i in range(3)]
        self.write(tmp_path / "p", rows)
        report = HO.pilot_report(tmp_path / "p")
        assert report["verdict"] == "STOP" and report["overall"]["clear_rate"] < HO.PILOT_MAX_RATE
        assert report["stopped_by"] == ["England: 3 of 10 fields cleared on exhaustion (0.3)"]

    def test_a_pilot_is_reported_when_every_field_is_decided(self, tmp_path: Path) -> None:
        self.write(tmp_path / "p", [("a", "Peru", "keep", HO.COUNTED)])
        HO._write_json(tmp_path / "p" / HO.REASK_FILE, {"after_round": 0, "fields": {"a": ["x"]}})
        with pytest.raises(HO.HandoffStepError, match="still wait"):
            HO.pilot_report(tmp_path / "p")
