"""Lane WC answers by role (owner decision D6, 2026-10-08): the check rounds and lane WN's write
round are the fact checker's (Opus, high, since the tier move of wc-fc-1, D51), the verification
rounds lane WC's own web verifier's (`wc_web_verifier`, Opus, high: D45/D51 after wc-wv-1/2; lane E's
verification stays the shared `web_verifier`'s), the judge the pilot judge's (Opus, xhigh), the
adversarial second check of a standing defect lane WC's own `wc_adversarial` (Opus, high: D134). A brief takes
its model, role and agent family from
`roles.ROLES`; an import accepts only a Claude answer given in the round's role; a chunk is judged
by a sample (`judge-export --sample N --seed S`) that never approves a plan.

The briefs' texts are pinned in `test_wc.py` and `test_wn.py`. No socket, no model, no database.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
if str(REPO / "scripts" / "remediation") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts" / "remediation"))

import roles as RO  # noqa: E402
from phase3.run import read_jsonl  # noqa: E402
from wc import cli as C  # noqa: E402
from wc import prompts as P  # noqa: E402
from wc import prompts_sonnet as P2  # noqa: E402

from tests.remediation import wc_fixtures as FX  # noqa: E402
from tests.remediation import wn_fixtures as WX  # noqa: E402
from tests.remediation.test_wc import _judgement, _run  # noqa: E402
from tests.remediation.test_wc_verify import _answers, _checked, _hv, _rows  # noqa: E402
from tests.remediation.wc_fixtures import OH, M, wiki_cache  # noqa: E402,F401

#: A Phase-4 text the check keeps whole and one it keeps in part (`test_wc_list`).
SITE_KEPT = "2b000000-0000-4000-8000-00000000002b"
SITE_PART = "2a000000-0000-4000-8000-00000000002a"


def _no_braces_left(text: str) -> None:
    assert "{family}" not in text and "{model}" not in text and "{role}" not in text
    assert "{wiki_cache_note}" not in text and "{wiki_cache}" not in text


# ------------------------------------------------------------------------------ the briefs
@pytest.mark.usefixtures("registry_until_d153")
def test_the_check_brief_is_the_fact_checkers_and_names_the_registry_model_and_role(
    tmp_path: Path,
) -> None:
    run, handoff = _run(tmp_path)
    text = C.brief(run, handoff, "wc-0002")
    entry = RO.role("fact_checker")
    assert (entry.model, entry.effort) == ("claude-opus-5-5", "high")
    assert "You are Opus checker wc-0002" in text
    assert f"--model {entry.model} --role fact_checker" in text
    assert "--answered-by opus-check-r1-wc-0002" in text
    _no_braces_left(text)
    assert "claude-sonnet-5-5" not in text and "<the model id" not in text


def test_every_brief_sends_the_agent_to_the_shared_wikipedia_cache_first(tmp_path: Path) -> None:
    run, handoff = _run(tmp_path)
    cache = C._shown(C.WIKI_CACHE)
    note = P.WIKI_CACHE_NOTE.format(wiki_cache=cache)
    run_v = _checked(tmp_path / "v")
    C.cmd_verify_export(run_v, _hv(tmp_path / "v"), batch_size=5)
    for text in (
        C.brief(run, handoff, "wc-0001"),
        C.verify_brief(run_v, _hv(tmp_path / "v"), "verify-0001"),
    ):
        assert note in text
        assert "the Wikipedia cache named below is the one exception" in text
        assert (
            "A 403 or 429" not in text
            and "HTTP 403 or 429 is a throttle and NEVER a finding" in text
        )
        # a checker / verifier never takes the cached article for confirmation, and has no request cap
        assert "NEVER independent confirmation" in text and "no cap on requests" in text
        assert "a few requests" not in text and "sparingly" not in text
    assert cache.startswith(str(tmp_path)) or cache.endswith("wiki_cache")


def test_the_cache_the_briefs_name_is_the_one_the_fetcher_fills(monkeypatch) -> None:
    monkeypatch.undo()
    assert C.WIKI_CACHE == REPO / "output" / "remediation" / "final-2026-10-08" / "wiki_cache"
    assert C._shown(C.WIKI_CACHE) == "output/remediation/final-2026-10-08/wiki_cache"


def test_a_brief_refuses_to_send_an_agent_to_a_cache_that_is_not_there(
    tmp_path: Path,
    wiki_cache: Path,  # noqa: F811
) -> None:
    run, handoff = _run(tmp_path)
    (wiki_cache / "INDEX.jsonl").unlink()
    with pytest.raises(C.WcRunError, match="shared Wikipedia cache is missing"):
        C.brief(run, handoff, "wc-0001")


@pytest.mark.usefixtures("registry_until_d153")
def test_the_verify_brief_is_the_web_verifiers_and_the_judge_brief_the_pilot_judges(
    tmp_path: Path,
) -> None:
    run = _checked(tmp_path)
    C.cmd_verify_export(run, _hv(tmp_path), batch_size=5)
    verify = C.verify_brief(run, _hv(tmp_path), "verify-0001")
    assert "You are Opus verifier verify-0001" in verify
    assert "--model claude-opus-5-5 --role wc_web_verifier" in verify
    assert "--answered-by opus-wc-verify-0001" in verify
    assert "--role web_verifier" not in verify and "--role fact_checker" not in verify
    _no_braces_left(verify)
    built = FX.build_run(tmp_path / "b", _rows(), _answers(), pilot=True, judged=False)[0]
    handoff = tmp_path / "b" / "handoff" / "judge"
    C.cmd_judge_export(built, handoff, batch_size=5)
    judge = C.judge_brief(built, handoff, "judge-0001")
    assert "You are Opus judge judge-0001" in judge
    assert "--model claude-opus-5-5 --role pilot_judge" in judge
    assert "--answered-by opus-wc-judge-judge-0001" in judge
    _no_braces_left(judge)
    assert RO.role("pilot_judge").effort == "xhigh"


@pytest.mark.usefixtures("registry_until_d153")
def test_the_write_brief_of_lane_wn_is_the_fact_checkers_too(tmp_path: Path) -> None:
    """No writer role is registered: the web research that writes a sentence on a quote is the fact
    checker's (Opus, high, since the tier move of wc-fc-1)."""
    run = tmp_path / "wn"
    run.mkdir()
    C.cmd_read(run, runner=FX.ReadRunner([WX.wn_row(WX.SITE_N)]))
    handoff = tmp_path / "wn-w"
    C.cmd_export(
        run,
        handoff,
        batch_size=5,
        exclude=None,
        after=[],
        pilot=None,
        seed=None,
        wn=True,
        wn_contract=1,
    )
    text = C.brief(run, handoff, "wn-0001")
    assert "You are Opus writer wn-0001" in text
    assert "--answered-by opus-write-wn-0001 --model claude-opus-5-5 --role fact_checker" in text
    _no_braces_left(text)
    # a writer reads the article first; its text is no second witness for what it must establish
    assert P.WIKI_CACHE_NOTE_WRITER.format(wiki_cache=C._shown(C.WIKI_CACHE)) in text
    assert "NEVER independent confirmation" not in text and "needs a page from outside it" in text


# ------------------------------------------------------------------------------ the imports
def _record(handoff: Path, answers: dict[str, str], *, by: str, model: str) -> None:
    FX.record_answers(handoff, answers, by=by, model=model)


def test_a_minimax_check_answer_is_never_imported(tmp_path: Path) -> None:
    run, handoff = tmp_path / "runs" / "wc-test", tmp_path / "handoff" / "wc-test-r1"
    run.mkdir(parents=True)
    C.cmd_read(run, runner=FX.ReadRunner(_rows()))
    C.cmd_export(run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None)
    _record(handoff, _answers(), by="opus-check", model=OH.MINIMAX_MODEL)
    with pytest.raises(C.WcRunError, match="answered by MiniMax.*never imported"):
        C.cmd_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    assert not (run / "round-1" / "ANSWERS.jsonl").exists()


def test_a_minimax_verification_answer_is_never_imported_and_verify_void_is_the_way_back(
    tmp_path: Path,
) -> None:
    run = _checked(tmp_path)
    handoff = _hv(tmp_path)
    C.cmd_verify_export(run, handoff, batch_size=5)
    answers = {
        FX.SITE_A: FX.verification(FX.SITE_A, ["SUPPORTED"] * 3),
        FX.SITE_B: FX.verification(FX.SITE_B, ["SUPPORTED"] * 2),
    }
    _record(handoff, answers, by="opus-verify", model=OH.MINIMAX_MODEL)
    with pytest.raises(C.WcRunError, match="verify-void"):
        C.cmd_verify_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    assert not (run / "verify" / "round-1" / "VERIFIED.jsonl").exists()


def test_a_minimax_judge_answer_is_never_imported(tmp_path: Path) -> None:
    run = FX.build_run(tmp_path, _rows(), _answers(), pilot=True, judged=False)[0]
    handoff = tmp_path / "handoff" / "judge"
    C.cmd_judge_export(run, handoff, batch_size=5)
    answers = {
        site_id: json.dumps(
            {
                "site_id": site_id,
                "kept": [
                    {"k": k, "verdict": "SUPPORTED", "quotes": [], "note": "judged"}
                    for k in range(1, C._judge_counts(final)[0] + 1)
                ],
                "dropped": [
                    {"d": d, "verdict": "DROP_OK", "quotes": [], "note": "judged"}
                    for d in range(1, C._judge_counts(final)[1] + 1)
                ],
                "coherent": True,
                "note": "judged",
            }
        )
        for site_id, final in C._finals(run).items()
    }
    _record(handoff, answers, by="opus-judge", model=OH.MINIMAX_MODEL)
    with pytest.raises(C.WcRunError, match="never imported"):
        C.cmd_judge_import(run, handoff, client=FX.FakeClient(), pace=0.0)


@pytest.mark.usefixtures("registry_until_d153")
@pytest.mark.parametrize(
    ("by", "model", "match"),
    [
        ("web_verifier:sonnet-check-r1", OH.SONNET_MODEL, "was given in role web_verifier"),
        ("pilot_judge:opus-check-r1", OH.OPUS_MODEL, "was given in role pilot_judge"),
        ("wc_web_verifier:opus-check-r1", OH.OPUS_MODEL, "was given in role wc_web_verifier"),
        ("fact_checker:opus-check-r1", OH.SONNET_MODEL, "registered to claude-opus-5-5"),
    ],
)
def test_a_check_answer_given_in_another_role_or_under_another_stamp_is_refused(
    tmp_path: Path, by: str, model: str, match: str
) -> None:
    run, handoff = tmp_path / "runs" / "wc-test", tmp_path / "handoff" / "wc-test-r1"
    run.mkdir(parents=True)
    C.cmd_read(run, runner=FX.ReadRunner(_rows()))
    C.cmd_export(run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None)
    _record(handoff, _answers(), by=by, model=model)
    with pytest.raises(C.WcRunError, match=match):
        C.cmd_import(run, handoff, client=FX.FakeClient(), pace=0.0)


def test_an_answer_in_the_rounds_own_role_imports_and_so_does_a_legacy_unnamed_claude_answer(
    tmp_path: Path,
) -> None:
    run, handoff = tmp_path / "runs" / "wc-test", tmp_path / "handoff" / "wc-test-r1"
    run.mkdir(parents=True)
    C.cmd_read(run, runner=FX.ReadRunner(_rows()))
    C.cmd_export(run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None)
    answers = _answers()
    _record(
        handoff,
        {FX.SITE_A: answers[FX.SITE_A]},
        by="fact_checker:opus-check-r1",
        model=OH.OPUS_MODEL,
    )
    rest = {k: v for k, v in answers.items() if k != FX.SITE_A}
    _record(handoff, rest, by="sonnet-check", model=OH.SONNET_MODEL)  # recorded before the registry
    assert C.cmd_import(run, handoff, client=FX.FakeClient(), pace=0.0)["answers"] == 3
    rows = read_jsonl(run / "round-1" / "ANSWERS.jsonl")
    assert {r["answered_by"] for r in rows} >= {"fact_checker:opus-check-r1-wc-0001"}


# ------------------------------------------------------------------------------ the adversary
def _p4_rows() -> list[dict]:
    return [
        FX.row(SITE_KEPT, WX.P4_TEXT, raw_data=WX.p4_site_raw(), name="Tarxien Kept"),
        FX.row(SITE_PART, WX.P4_TEXT, raw_data=WX.p4_site_raw(), name="Tarxien Part"),
    ]


def _defect(site_id: str, sha: str, **change) -> dict:
    line = {
        "basis": "W", "candidates": [], "claim": "They date to 3150 BC", "desc_sha256": sha,
        "mapped_by": "m", "name": "x", "owner_lane": "WA", "proven": True,
        "quote": "The temples date from 2500 BC.", "quote_outcome": "found", "run": "wb-1",
        "sentence": 2, "sentence_text": WX.P4_SENTENCES[1], "site_id": site_id, "stage": "verify",
        "url": FX.WIKI, "verifier": "v",
    }  # fmt: skip
    return {**line, **change}


def _adversarial_export(tmp_path: Path, **change):
    run = tmp_path / "runs" / "adv"
    run.mkdir(parents=True)
    C.cmd_read(run, runner=FX.ReadRunner(_p4_rows()))
    sha = M.text_sha256(WX.P4_TEXT)
    found = tmp_path / "d.jsonl"
    found.write_text(json.dumps(_defect(SITE_KEPT, sha)) + "\n", encoding="utf-8")
    listing = tmp_path / "list.txt"
    C.cmd_defect_sites(run, [found], listing)
    options = {
        "batch_size": 5, "exclude": None, "after": [], "pilot": None, "seed": None,
        "sites": listing, "defects": listing.with_name("list.txt.report.json"),
        "adversarial": True, "list_rule": None,
    }  # fmt: skip
    handoff = tmp_path / "handoff" / "adv-r1"
    return run, handoff, C.cmd_export(run, handoff, **{**options, **change})


@pytest.mark.usefixtures("registry_until_d153")
def test_an_adversarial_run_asks_the_adversarial_question_and_is_answered_in_that_role(
    tmp_path: Path,
) -> None:
    run, handoff, summary = _adversarial_export(tmp_path)
    assert C.run_kind(run) == C.KIND_LIST and C.run_adversarial(run) is True
    assert json.loads((run / C.POPULATION_FILE).read_text("utf-8"))["adversarial"] is True
    (line,) = OH.manifest(handoff)
    prompt = (handoff / line["prompt_path"]).read_text(encoding="utf-8")
    assert prompt.startswith(P2.ADVERSARIAL_OPENING)
    assert "A LATER WEB CHECK REPORTED A CLAIM OF THIS DESCRIPTION CONTRADICTED" in prompt
    assert "THIS TEXT IS NOT TRIMMED" in prompt  # the Phase-4 rule is still there
    text = C.brief(run, handoff, "wc-0001")
    # lane WC's own adversarial role on Opus (owner decision D134, D45), not the shared Sonnet one
    assert "You are Opus checker wc-0001" in text
    assert "--model claude-opus-5-5 --role wc_adversarial" in text
    assert "--answered-by opus-check-r1-wc-0001" in text
    assert RO.role("wc_adversarial").effort == "high"
    assert RO.role("adversarial").model == "claude-sonnet-5-5"  # the shared role did not move


def test_a_plain_list_run_does_not_ask_the_adversarial_question(tmp_path: Path) -> None:
    run, handoff, _ = _adversarial_export(tmp_path / "a")
    plain_run, plain_handoff, _ = _adversarial_export(tmp_path / "p", adversarial=False)
    (line,) = OH.manifest(plain_handoff)
    prompt = (plain_handoff / line["prompt_path"]).read_text(encoding="utf-8")
    assert P2.ADVERSARIAL_OPENING not in prompt and prompt.startswith("You check one site")
    assert C.run_adversarial(plain_run) is False and "--role fact_checker" in C.brief(
        plain_run, plain_handoff, "wc-0001"
    )


def test_the_adversarial_export_needs_a_report_and_is_no_pilot_and_no_wn_run(
    tmp_path: Path,
) -> None:
    with pytest.raises(C.WcRunError, match="goes with --defects"):
        _adversarial_export(tmp_path / "a", defects=None)
    with pytest.raises(C.WcRunError, match="no --wn, no --pilot"):
        _adversarial_export(tmp_path / "b", pilot=1, seed=3)
    with pytest.raises(C.WcRunError, match="no --wn, no --pilot"):
        _adversarial_export(tmp_path / "c", wn=True)


@pytest.mark.usefixtures("registry_until_d153")
@pytest.mark.parametrize(
    ("by", "model", "match"),
    [
        ("opus-check-r1", OH.OPUS_MODEL, "names no role"),
        ("fact_checker:sonnet-check-r1", OH.SONNET_MODEL, "was given in role fact_checker"),
        ("adversarial:sonnet-check-r1", OH.SONNET_MODEL, "was given in role adversarial"),
        ("wc_adversarial:sonnet-check-r1", OH.SONNET_MODEL, "registered to claude-opus-5-5"),
    ],
)
def test_only_the_adversarial_role_answers_an_adversarial_check(
    tmp_path: Path, by: str, model: str, match: str
) -> None:
    run, handoff, _ = _adversarial_export(tmp_path)
    answer = FX.answer(SITE_KEPT, [FX.keep(1, FX.Q_COMPLEX), FX.drop(2), FX.keep(3, FX.Q_ZAMMIT)])
    _record(handoff, {SITE_KEPT: answer}, by=by, model=model)
    with pytest.raises(C.WcRunError, match=match):
        C.cmd_import(run, handoff, client=FX.FakeClient(), pace=0.0)


# ------------------------------------------------------------------------------ the sampled judge
def _chunk(tmp_path: Path) -> Path:
    return FX.build_run(tmp_path, _rows(), _answers(), pilot=False)[0]


def _judge_answers(run: Path) -> dict[str, str]:
    answers = {}
    for site_id, final in C._finals(run).items():
        kept, dropped = C._judge_counts(final)
        answers[site_id] = json.dumps(
            {
                "site_id": site_id,
                "kept": [
                    {"k": k, "verdict": "SUPPORTED", "quotes": [], "note": "judged"}
                    for k in range(1, kept + 1)
                ],
                "dropped": [
                    {"d": d, "verdict": "DROP_OK", "quotes": [], "note": "judged"}
                    for d in range(1, dropped + 1)
                ],
                "coherent": True,
                "note": "judged",
            }
        )
    return answers


def test_a_chunk_is_judged_by_a_seeded_sample_and_the_result_records_the_draw(
    tmp_path: Path,
) -> None:
    run = _chunk(tmp_path)
    first = C.cmd_judge_export(run, tmp_path / "j1", batch_size=5, sample=2, seed=11)
    assert first["questions"] == 2 and first["sample"] == {"sites": 2, "seed": 11, "of": 3}
    record = json.loads((run / "judge" / "ROUND.json").read_text(encoding="utf-8"))
    asked = sorted(label for labels in record["batches"].values() for label in labels)
    assert len(asked) == 2 and record["sample"] == first["sample"]
    again = tmp_path / "again"
    shutil_copy = FX.build_run(again, _rows(), _answers(), pilot=False)[0]
    C.cmd_judge_export(shutil_copy, again / "j", batch_size=5, sample=2, seed=11)
    other = json.loads((shutil_copy / "judge" / "ROUND.json").read_text(encoding="utf-8"))
    assert sorted(l for ls in other["batches"].values() for l in ls) == asked  # the seed decides
    FX.record_answers(
        tmp_path / "j1",
        {label: answer for label, answer in _judge_answers(run).items() if label in asked},
        by="opus-judge",
    )
    result = C.cmd_judge_import(run, tmp_path / "j1", client=FX.FakeClient(), pace=0.0)
    assert result["passed"] is True and result["sample"] == record["sample"]
    assert result["measured"]["sites"] == 2


def test_a_whole_judge_records_no_sample(tmp_path: Path) -> None:
    run = _chunk(tmp_path)
    summary = C.cmd_judge_export(run, tmp_path / "j", batch_size=5)
    assert summary["questions"] == 3 and summary["sample"] is None
    FX.record_answers(tmp_path / "j", _judge_answers(run), by="opus-judge")
    assert "sample" not in C.cmd_judge_import(run, tmp_path / "j", client=FX.FakeClient(), pace=0.0)


@pytest.mark.parametrize(
    ("kw", "match"),
    [
        ({"sample": 2}, "go together"),
        ({"seed": 2}, "go together"),
        ({"sample": 4, "seed": 1}, "a sample of 4 from 3 judgeable"),
        ({"sample": 0, "seed": 1}, "a sample of 0 from 3 judgeable"),
    ],
)
def test_a_sample_needs_its_seed_and_fits_the_chunk(tmp_path: Path, kw: dict, match: str) -> None:
    with pytest.raises(C.WcRunError, match=match):
        C.cmd_judge_export(_chunk(tmp_path), tmp_path / "j", batch_size=5, **kw)


def test_a_pilot_is_judged_whole_and_a_sampled_verdict_approves_no_plan(tmp_path: Path) -> None:
    run, plan = FX.build_run(tmp_path, _rows(), _answers(), pilot=True, judged=False)
    with pytest.raises(C.WcRunError, match="a pilot is judged whole"):
        C.cmd_judge_export(run, tmp_path / "j", batch_size=5, sample=2, seed=1)
    assert not (run / "judge" / "ROUND.json").exists()
    # a judged pilot whose result was marked as a sample (by hand) approves nothing
    FX.judge_all(run, tmp_path / "jw")
    result_path = run / "judge" / "RESULT.json"
    assert C.pilot_approval([plan])
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result_path.write_text(json.dumps({**result, "sample": {"sites": 1}}), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="a sampled verdict approves no plan"):
        C.pilot_approval([plan])


def _list_chunk(root: Path) -> Path:
    keeps_all = FX.answer(
        SITE_KEPT, [FX.keep(1, FX.Q_COMPLEX), FX.keep(2, FX.Q_DATE), FX.keep(3, FX.Q_ZAMMIT)]
    )
    drops = FX.answer(SITE_PART, [FX.keep(1, FX.Q_COMPLEX), FX.drop(2), FX.drop(3)])
    return WX.build_list_run(
        root, _p4_rows(), [SITE_KEPT, SITE_PART], {SITE_KEPT: keeps_all, SITE_PART: drops},
        name="wcl-sample",
    )[0]  # fmt: skip


def test_a_sample_leaves_out_the_sites_a_list_run_does_not_write(tmp_path: Path) -> None:
    """A Phase-4 text whose check keeps every sentence is `unchanged` or `defect-kept`: nothing of
    it is written, so nothing of it is judged."""
    run = _list_chunk(tmp_path / "a")
    finals = C._finals(run)
    assert finals[SITE_KEPT]["planned"] is False and finals[SITE_PART]["planned"] is True
    summary = C.cmd_judge_export(run, tmp_path / "j", batch_size=5, sample=1, seed=1)
    assert summary["sample"]["of"] == 1
    (line,) = OH.manifest(tmp_path / "j")
    assert line["label"] == SITE_PART
    with pytest.raises(C.WcRunError, match="a sample of 2 from 1 judgeable"):
        C.cmd_judge_export(
            _list_chunk(tmp_path / "b"), tmp_path / "j2", batch_size=5, sample=2, seed=1
        )


def test_a_sampled_judge_of_a_wn_chunk_owes_no_pilot_minimum(tmp_path: Path) -> None:
    rows = [WX.wn_row(WX.SITE_N), WX.wn_row("1b000000-0000-4000-8000-00000000000b")]
    other = "1b000000-0000-4000-8000-00000000000b"
    run, _ = WX.build_wn_run(
        tmp_path,
        rows,
        {WX.SITE_N: WX.good(WX.SITE_N), other: WX.good(other)},
        pilot=False,
    )
    summary = C.cmd_judge_export(run, tmp_path / "j", batch_size=5, sample=1, seed=1)
    assert summary["questions"] == 1
    FX.record_answers(tmp_path / "j", {k: v for k, v in _judge_answers(run).items()
                                       if k in {line["label"] for line in OH.manifest(tmp_path / "j")}},
                      by="opus-judge")  # fmt: skip
    result = C.cmd_judge_import(run, tmp_path / "j", client=FX.FakeClient(), pace=0.0)
    assert result["passed"] is True and "minimum" not in result["measured"]


def test_the_command_line_takes_the_new_options() -> None:
    parser = C.build_parser()
    judge = parser.parse_args(
        ["judge-export", "--run-dir", "r", "--handoff", "h", "--sample", "55", "--seed", "9"]
    )
    assert (judge.sample, judge.seed) == (55, 9)
    export = parser.parse_args(
        [
            "export",
            "--run-dir",
            "r",
            "--handoff",
            "h",
            "--sites",
            "f",
            "--defects",
            "d",
            "--adversarial",
        ]
    )
    assert export.adversarial is True
    assert parser.parse_args(["export", "--run-dir", "r", "--handoff", "h"]).adversarial is False


# ------------------------------------------------------------------------------ the role is named
NEW = "2026-10-09T09:00:00+00:00"  # after the registry (2026-10-08)


def _check_round(tmp_path: Path) -> tuple[Path, Path]:
    run, handoff = tmp_path / "runs" / "wc-test", tmp_path / "handoff" / "wc-test-r1"
    run.mkdir(parents=True)
    C.cmd_read(run, runner=FX.ReadRunner(_rows()))
    C.cmd_export(run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None)
    return run, handoff


@pytest.mark.parametrize("model", [OH.HAIKU_MODEL, OH.SONNET_MODEL, OH.OPUS_MODEL])
def test_an_answer_given_now_names_the_rounds_role_whatever_its_model(
    tmp_path: Path, model: str
) -> None:
    """Without `--role` a Haiku answer could enter any round: the stamp was never compared."""
    run, handoff = _check_round(tmp_path)
    FX.record_answers(handoff, _answers(), by="anyname-wc", model=model, at=NEW)
    with pytest.raises(C.WcRunError, match="names no role.*answer --role fact_checker"):
        C.cmd_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    assert not (run / "round-1" / "ANSWERS.jsonl").exists()


def test_the_verification_and_the_judge_name_their_role_from_the_registry_day_on(
    tmp_path: Path,
) -> None:
    run = _checked(tmp_path)
    handoff = _hv(tmp_path)
    C.cmd_verify_export(run, handoff, batch_size=5)
    answers = {
        FX.SITE_A: FX.verification(FX.SITE_A, ["SUPPORTED"] * 3),
        FX.SITE_B: FX.verification(FX.SITE_B, ["SUPPORTED"] * 2),
    }
    FX.record_answers(handoff, answers, by="anyname", model=OH.HAIKU_MODEL, at=NEW)
    with pytest.raises(C.WcRunError, match="names no role.*answer --role wc_web_verifier"):
        C.cmd_verify_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    pilot = FX.build_run(tmp_path / "j", _rows(), _answers(), pilot=True, judged=False)[0]
    judge = tmp_path / "handoff" / "judge"
    C.cmd_judge_export(pilot, judge, batch_size=5)
    FX.record_answers(judge, _judge_answers(pilot), by="anyname", model=OH.SONNET_MODEL, at=NEW)
    with pytest.raises(C.WcRunError, match="names no role.*answer --role pilot_judge"):
        C.cmd_judge_import(pilot, judge, client=FX.FakeClient(), pace=0.0)


# ------------------------------------------------------------------------ one agent, one role
def test_one_agent_cannot_check_and_then_verify_the_same_site_under_two_role_prefixes(
    tmp_path: Path,
) -> None:
    run, handoff = _check_round(tmp_path)
    FX.record_answers(handoff, _answers(), by="fact_checker:agent-7", model=OH.OPUS_MODEL, at=NEW)
    C.cmd_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    verify = tmp_path / "handoff" / "wc-test-verify"
    C.cmd_verify_export(run, verify, batch_size=5)
    answers = {
        FX.SITE_A: FX.verification(FX.SITE_A, ["SUPPORTED"] * 3),
        FX.SITE_B: FX.verification(FX.SITE_B, ["SUPPORTED"] * 2),
    }
    FX.record_answers(verify, answers, by="wc_web_verifier:agent-7", model=OH.OPUS_MODEL, at=NEW)
    # the checkers are fact_checker:agent-7-wc-0001; this verifier is the same agent in another role
    for line in OH.manifest(verify):
        path = verify / line["answer_path"]
        stored = json.loads(path.read_text(encoding="utf-8"))
        stored["answered_by"] = "wc_web_verifier:agent-7-wc-0001"
        path.write_text(json.dumps(stored), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="checked or verified this site before"):
        C.cmd_verify_import(run, verify, client=FX.FakeClient(), pace=0.0)
    assert not (run / "verify" / "round-1" / "VERIFIED.jsonl").exists()


def test_a_judge_who_is_a_checker_under_another_role_prefix_is_not_independent(
    tmp_path: Path,
) -> None:
    run = FX.build_run(tmp_path, _rows(), _answers(), pilot=True, judged=False)[0]
    handoff = tmp_path / "handoff" / "judge"
    C.cmd_judge_export(run, handoff, batch_size=5)
    # the checkers answered as `opus-check-wc-0001` (recorded before the registry)
    FX.record_answers(handoff, _judge_answers(run), by="pilot_judge:x", model=OH.OPUS_MODEL, at=NEW)
    for line in OH.manifest(handoff):
        path = handoff / line["answer_path"]
        stored = json.loads(path.read_text(encoding="utf-8"))
        stored["answered_by"] = "pilot_judge:opus-check-wc-0001"
        path.write_text(json.dumps(stored), encoding="utf-8")
    result = C.cmd_judge_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    assert result["measured"]["independent"] == 0
    assert any("judged by a checker or verifier of the run" in f for f in result["failures"])


# ------------------------------------------------------- a chunk is written after its sampled judge
def _approved_chunk(tmp_path: Path) -> tuple[Path, Path, Path]:
    pilot = FX.build_run(tmp_path / "p", _rows(), _answers(), pilot=True)[1]
    run, plan = FX.build_run(tmp_path / "c", _rows(), _answers(), pilot=False)
    return pilot, run, plan


def _sample_answers(run: Path, handoff: Path, *, wrong: bool) -> dict[str, str]:
    record = json.loads((run / "judge" / "ROUND.json").read_text(encoding="utf-8"))
    asked = {label for labels in record["batches"].values() for label in labels}
    answers = {label: a for label, a in _judge_answers(run).items() if label in asked}
    if wrong:
        counts = {label: C._judge_counts(C._finals(run)[label]) for label in sorted(asked)}
        label = next(label for label, (kept, _) in counts.items() if kept)
        kept, dropped = counts[label]
        answers[label] = _judgement(
            label, ["SUPPORTED"] * (kept - 1) + ["WRONG"], ["DROP_OK"] * dropped
        )
    return answers


def test_a_chunk_whose_sampled_judge_is_unanswered_failed_or_for_another_plan_is_not_written(
    tmp_path: Path,
) -> None:
    pilot, run, plan = _approved_chunk(tmp_path)
    assert len(C.pilot_approval([pilot, plan])) == 1  # no judge round: the sample is the operator's
    handoff = tmp_path / "handoff" / "sample"
    C.cmd_judge_export(run, handoff, batch_size=5, sample=2, seed=3)
    with pytest.raises(C.WcRunError, match="exported and not imported"):
        C.pilot_approval([pilot, plan])
    FX.record_answers(handoff, _sample_answers(run, handoff, wrong=True), by="opus-judge")
    assert C.cmd_judge_import(run, handoff, client=FX.FakeClient(), pace=0.0)["passed"] is False
    with pytest.raises(C.WcRunError, match="sampled judge did not pass"):
        C.pilot_approval([pilot, plan])


def test_a_chunk_whose_sampled_judge_passed_on_this_plan_is_written_and_only_this_plan(
    tmp_path: Path,
) -> None:
    pilot, run, plan = _approved_chunk(tmp_path)
    handoff = tmp_path / "handoff" / "sample"
    C.cmd_judge_export(run, handoff, batch_size=5, sample=2, seed=3)
    FX.record_answers(handoff, _sample_answers(run, handoff, wrong=False), by="opus-judge")
    assert C.cmd_judge_import(run, handoff, client=FX.FakeClient(), pace=0.0)["passed"] is True
    assert len(C.pilot_approval([pilot, plan])) == 1
    result_path = run / "judge" / "RESULT.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result_path.write_text(json.dumps({**result, "plan_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="not the plan the sampled judge judged"):
        C.pilot_approval([pilot, plan])


# --------------------------------------------- lane WC's roles after its calibrations of 2026-10-24
#: The roles lane WC binds its stages to, quoted as a name in code (`"fact_checker"`): a role used by
#: one lane only may move for that lane's calibration (D51); a shared one gets a lane role (D45).
_ROLE_LITERAL = r"""["']{name}["']"""
#: Files that name every role by design: the registry, the web rules, the mutation sweeps' anchors.
_REGISTRY_FILES = {"roles.py", "web_rules.py", "mutation_sweep.py"}


def _code_naming(role_name: str) -> set[str]:
    import re

    pattern = re.compile(_ROLE_LITERAL.format(name=re.escape(role_name)))
    root = REPO / "scripts" / "remediation"
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if path.name not in _REGISTRY_FILES and pattern.search(path.read_text(encoding="utf-8"))
    }


def test_the_fact_checker_and_lane_wcs_web_verifier_answer_lane_wc_only() -> None:
    """D51 moved `fact_checker` to Opus because no other lane answers as it (the card lane has
    `card_fact_checker`); `wc_web_verifier` is lane WC's own. A new user of either name in another
    lane's code would ride on lane WC's calibration: it gets a role of its own instead (D45)."""
    assert _code_naming("fact_checker") == {"wc/cli.py"}
    assert _code_naming("wc_web_verifier") == {"wc/cli.py"}
    # the shared verifier is still the other lanes' (identity, lane E, image identity)
    shared = _code_naming("web_verifier")
    assert {"wc/prompts_enrich.py", "image_roles/identity.py"} <= shared
    assert not any(path.startswith("wc/") and path != "wc/prompts_enrich.py" for path in shared)


@pytest.mark.usefixtures("registry_until_d153")
def test_every_wc_run_kind_but_lane_e_is_verified_by_wc_web_verifier(tmp_path: Path) -> None:
    """`verify_role`: plain, site-list (the defect runs, the D10 re-check) and WN runs are verified by
    lane WC's own role; an enrichment run by lane E's verifier, the shared `web_verifier`."""
    roles = {}
    for kind in (C.KIND_WC, C.KIND_LIST, C.KIND_WN, C.KIND_ENRICH):
        run = tmp_path / kind
        run.mkdir()
        (run / C.POPULATION_FILE).write_text(json.dumps({"kind": kind}), encoding="utf-8")
        roles[kind] = C.verify_role(run)
    assert roles == {
        C.KIND_WC: "wc_web_verifier",
        C.KIND_LIST: "wc_web_verifier",
        C.KIND_WN: "wc_web_verifier",
        C.KIND_ENRICH: "web_verifier",
    }
    legacy = tmp_path / "legacy"  # exported before 2026-10-01: no kind recorded, a plain WC run
    legacy.mkdir()
    (legacy / C.POPULATION_FILE).write_text(json.dumps({"pilot": None}), encoding="utf-8")
    assert C.verify_role(legacy) == "wc_web_verifier"
    assert (RO.role("wc_web_verifier").model, RO.role("web_verifier").model) == (
        "claude-opus-5-5",
        "claude-sonnet-5-5",
    )


@pytest.mark.usefixtures("registry_until_d153")
@pytest.mark.parametrize(
    ("by", "model", "match"),
    [
        ("web_verifier:sonnet-v", OH.SONNET_MODEL, "was given in role web_verifier"),
        ("wc_web_verifier:sonnet-v", OH.SONNET_MODEL, "registered to claude-opus-5-5"),
        ("fact_checker:opus-v", OH.OPUS_MODEL, "was given in role fact_checker"),
    ],
)
def test_a_wc_verification_given_as_the_shared_verifier_or_on_sonnet_is_refused(
    tmp_path: Path, by: str, model: str, match: str
) -> None:
    """The shared `web_verifier` failed lane WC's calibrations on Sonnet: its answer no longer enters a
    WC verification round, and neither does a Sonnet answer stamped as lane WC's own role."""
    run = _checked(tmp_path)
    handoff = _hv(tmp_path)
    C.cmd_verify_export(run, handoff, batch_size=5)
    answers = {
        FX.SITE_A: FX.verification(FX.SITE_A, ["SUPPORTED"] * 3),
        FX.SITE_B: FX.verification(FX.SITE_B, ["SUPPORTED"] * 2),
    }
    FX.record_answers(handoff, answers, by=by, model=model, at=NEW)
    with pytest.raises(C.WcRunError, match=match):
        C.cmd_verify_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    assert not (run / "verify" / "round-1" / "VERIFIED.jsonl").exists()


def test_a_wc_verification_in_lane_wcs_own_role_on_opus_imports(tmp_path: Path) -> None:
    run = _checked(tmp_path)
    handoff = _hv(tmp_path)
    C.cmd_verify_export(run, handoff, batch_size=5)
    answers = {
        FX.SITE_A: FX.verification(FX.SITE_A, ["SUPPORTED"] * 3),
        FX.SITE_B: FX.verification(FX.SITE_B, ["SUPPORTED"] * 2),
    }
    FX.record_answers(handoff, answers, by="wc_web_verifier:opus-v", model=OH.OPUS_MODEL, at=NEW)
    C.cmd_verify_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    rows = read_jsonl(run / "verify" / "round-1" / "VERIFIED.jsonl")
    assert {row["site_id"] for row in rows} == {FX.SITE_A, FX.SITE_B}


def test_lane_wcs_web_verifier_reads_the_verifier_rule() -> None:
    """A role added to the registry is classified in `web_rules` before a brief for it is built:
    lane WC's own verifier confirms or rejects, as the shared one does."""
    import web_rules as WR

    assert WR.rule_for_role(C.ROLE_VERIFY) == WR.VERIFIER_RULE
    assert WR.rule_for_role("web_verifier") == WR.VERIFIER_RULE


# ------------------------------------- decision O23: a chunk whose sampled judge failed is written
def _failed_chunk(tmp_path: Path) -> tuple[Path, Path, Path, dict[str, str]]:
    """A chunk whose sampled judge (every site drawn) failed: the first site with a kept text has
    its last two kept sentences UNSUPPORTED and WRONG (its first stays), the second one's kept text is
    incoherent, and the cleared site is judged on its drops alone."""
    pilot, run, plan = _approved_chunk(tmp_path)
    finals = C._finals(run)
    handoff = tmp_path / "handoff" / "o23"
    C.cmd_judge_export(run, handoff, batch_size=5, sample=len(finals), seed=3)
    counts = {label: C._judge_counts(final) for label, final in sorted(finals.items())}
    with_text = [label for label, (kept, _) in counts.items() if kept]
    assert len(with_text) == 2 and len(counts) == 3, counts
    wrong, incoherent = with_text
    answers = {}
    for label, (kept, dropped) in counts.items():
        verdicts = ["SUPPORTED"] * kept
        if label == wrong:
            verdicts[-2], verdicts[-1] = "UNSUPPORTED", "WRONG"
        answers[label] = _judgement(
            label, verdicts, ["DROP_OK"] * dropped, coherent=label != incoherent
        )
    FX.record_answers(handoff, answers, by="opus-judge")
    result = C.cmd_judge_import(run, handoff, client=FX.FakeClient(), pace=0.0)
    assert result["passed"] is False
    return pilot, run, plan, {"wrong": wrong, "incoherent": incoherent}


def test_o23_records_the_judges_drops_once_and_the_gate_writes_only_the_plan_built_on_them(
    tmp_path: Path,
) -> None:
    from phase4 import wc4

    pilot, run, plan, who = _failed_chunk(tmp_path)
    with pytest.raises(C.WcRunError, match="unless decision O23 is recorded"):
        C.pilot_approval([pilot, plan])
    dry = C.cmd_judge_drops(run, apply=False)
    assert dry["applied"] is False and not (run / "judge" / C.O23_FILE).exists()
    assert dry["sentences_dropped"] == {"judge-unsupported": 1, "judge-wrong": 1}
    assert [e["site_id"] for e in dry["excluded"]] == [who["incoherent"]]
    assert C.cmd_judge_drops(run, apply=True)["applied"] is True
    with pytest.raises(C.WcRunError, match="recorded for this run once"):
        C.cmd_judge_drops(run, apply=True)
    # the decision is recorded, the plan is still the judged one: not written
    with pytest.raises(C.WcRunError, match="was not built on the recorded decision O23"):
        C.pilot_approval([pilot, plan])
    before = {o["site_id"]: o for b in read_jsonl(plan) for o in b["outcomes"]}
    summary = C.cmd_build(run, first_batch=wc4.FIRST_BATCH)
    assert summary["o23"]["excluded"] == [who["incoherent"]]
    assert summary["o23"]["sentences_dropped"] == {"judge-unsupported": 1, "judge-wrong": 1}
    assert len(C.pilot_approval([pilot, plan])) == 1
    (decided,) = C.o23_approvals([pilot, plan])
    assert decided["excluded"] == 1 and decided["run"].endswith("wc-test")
    after = {o["site_id"]: o for b in read_jsonl(plan) for o in b["outcomes"]}
    assert who["incoherent"] not in after and set(after) == set(before) - {who["incoherent"]}
    record = json.loads((run / "judge" / C.O23_FILE).read_text(encoding="utf-8"))
    for label, outcome in after.items():
        evidence = outcome["evidence"]
        assert evidence[wc4.JUDGE_KEY]["decision"] == wc4.O23_DECISION  # every row names O23
        assert wc4.evidence_problems(evidence, outcome["description"], outcome["raw_data"]) == []
        marking = evidence["marking"]["old"]
        assert wc4.wc_problems(outcome["description"], outcome["raw_data"], marking=marking) == []
        dropped = record["sites"][label]["drops"]
        assert evidence[wc4.JUDGE_KEY]["drops"] == dropped
        if not dropped:
            assert outcome["description"] == before[label]["description"]
            continue
        assert label == who["wrong"] and sorted(dropped.values()) == [
            "judge-unsupported",
            "judge-wrong",
        ]
        for n, reason in dropped.items():
            sentence = next(s for s in evidence["sentences"] if s["n"] == int(n))
            assert sentence["verdict"] == "DROP" and sentence["reason"] == reason
            assert sentence["checked"]["verdict"] != "DROP"  # the check and the verifier kept it
        assert outcome["description"] not in (None, before[label]["description"])
        if outcome["description"] is not None:
            check = outcome["raw_data"][wc4.CHECK_KEY]
            numbers = sorted(int(n) for n in dropped)
            assert check[wc4.JUDGED_KEY] == {"decision": wc4.O23_DECISION, "dropped": numbers}
            assert check["verified_sha256"] == evidence[wc4.JUDGE_KEY]["judged_sha256"]
            assert check["verified_sha256"] != check["desc_sha256"]
    with pytest.raises(C.WcRunError, match="never imported again"):
        C.cmd_judge_import(run, tmp_path / "handoff" / "o23", client=FX.FakeClient(), pace=0.0)


def test_an_edited_o23_record_or_a_plan_not_built_on_it_is_not_written(tmp_path: Path) -> None:
    from phase4 import wc4

    pilot, run, plan, _ = _failed_chunk(tmp_path)
    C.cmd_judge_drops(run, apply=True)
    C.cmd_build(run, first_batch=wc4.FIRST_BATCH)
    assert len(C.pilot_approval([pilot, plan])) == 1
    path = run / "judge" / C.O23_FILE
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**record, "excluded": []}), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="was not built on the recorded decision O23"):
        C.pilot_approval([pilot, plan])
    path.write_text(json.dumps({**record, "result_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="not the judge's verdict as imported"):
        C.pilot_approval([pilot, plan])


def test_o23_decides_only_a_failed_independent_sampled_judge_of_the_judged_plan(
    tmp_path: Path,
) -> None:
    from phase4 import wc4

    # a passed sampled judge: nothing to decide
    _, passed, _ = _approved_chunk(tmp_path / "passed")
    C.cmd_judge_export(passed, tmp_path / "hp", batch_size=5, sample=2, seed=3)
    answers = _sample_answers(passed, tmp_path / "hp", wrong=False)
    FX.record_answers(tmp_path / "hp", answers, by="opus-judge")
    C.cmd_judge_import(passed, tmp_path / "hp", client=FX.FakeClient(), pace=0.0)
    with pytest.raises(C.WcRunError, match="the sampled judge passed"):
        C.cmd_judge_drops(passed, apply=False)
    # a pilot is judged whole: a failed pilot is never written
    pilot = FX.build_run(tmp_path / "pilot", _rows(), _answers(), pilot=True, judged=False)[0]
    C.cmd_judge_export(pilot, tmp_path / "hj", batch_size=5)
    answers = _sample_answers(pilot, tmp_path / "hj", wrong=True)
    FX.record_answers(tmp_path / "hj", answers, by="opus-judge")
    C.cmd_judge_import(pilot, tmp_path / "hj", client=FX.FakeClient(), pace=0.0)
    with pytest.raises(C.WcRunError, match="a pilot is judged whole"):
        C.cmd_judge_drops(pilot, apply=False)
    # a plan rebuilt after its judge is not the one whose sentence numbers the judge gave
    _, run, _, _ = _failed_chunk(tmp_path / "rebuilt")
    C.cmd_build(run, first_batch=wc4.FIRST_BATCH + 1)
    with pytest.raises(C.WcRunError, match="is not the plan the judge judged"):
        C.cmd_judge_drops(run, apply=False)
    # a judge who checked or verified the run is repaired, not decided around
    _, dependent, _, _ = _failed_chunk(tmp_path / "dependent")
    result_path = dependent / "judge" / "RESULT.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["measured"]["independent"] -= 1
    result_path.write_text(json.dumps(result), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="O23 decides only an independent verdict"):
        C.cmd_judge_drops(dependent, apply=False)


def test_the_command_line_takes_judge_drops() -> None:
    parser = C.build_parser()
    assert parser.parse_args(["judge-drops", "--run-dir", "r"]).apply is False
    assert parser.parse_args(["judge-drops", "--run-dir", "r", "--apply"]).apply is True


def test_the_o23_records_are_read_strictly() -> None:
    from phase4 import wc4

    good = {
        "decision": wc4.O23_DECISION,
        "decision_sha256": "a" * 64,
        "judge": "pilot_judge:x",
        "judged_sha256": "b" * 64,
        "drops": {"2": "judge-wrong"},
    }
    assert wc4.judge_drops_of(good) == {2: wc4.DropReason.JUDGE_WRONG}
    for broken, match in (
        ({**good, "decision": "O16"}, "not decision O23"),
        ({**good, "drops": {"2": "verify-wrong"}}, "not one of the judge's reasons"),
        ({**good, "drops": {"S2": "judge-wrong"}}, "not a sentence number"),
        ({**good, "judged_sha256": None}, "outside the judge's sample"),
        ({k: v for k, v in good.items() if k != "judge"}, "the judge record carries"),
    ):
        with pytest.raises((wc4.WcError, ValueError), match=match):
            wc4.judge_drops_of(broken)
    kept = [
        wc4.Decision(1, "One.", wc4.Verdict.KEEP, None, None),
        wc4.Decision(2, "Two.", wc4.Verdict.DROP, None, wc4.DropReason.UNSUPPORTED),
    ]
    with pytest.raises(wc4.WcError, match=r"the judge drops \[2\], which the verified text"):
        wc4.apply_judge_drops(kept, good)


def test_a_check_record_names_the_judges_drops_or_carries_none() -> None:
    from phase4 import wc4

    sentences = (
        wc4.CheckedSentence(1, wc4.Verdict.KEEP, None, (1,), ("c" * 64,)),
        wc4.CheckedSentence(2, wc4.Verdict.DROP, wc4.DropReason.JUDGE_WRONG, (), ()),
    )
    base = {
        "run": "r", "checker": next(iter(wc4.M.AI_SYSTEMS)), "checked_sha256": "d" * 64,
        "kept": 1, "of": 2, "trimmed": 0, "sentences": sentences, "desc_sha256": "e" * 64,
        "verifiers": ("v",), "verified_sha256": "f" * 64,
    }  # fmt: skip
    with pytest.raises(ValueError, match="dropped by the judge without the O23 record"):
        wc4.DescriptionCheck(**base)
    with pytest.raises(ValueError, match="the sentences say"):
        wc4.DescriptionCheck(**base, judged={"decision": wc4.O23_DECISION, "dropped": [1]})
    check = wc4.DescriptionCheck(**base, judged={"decision": wc4.O23_DECISION, "dropped": [2]})
    assert wc4.DescriptionCheck.from_dict(check.to_dict()) == check
    plain = wc4.DescriptionCheck(**{**base, "sentences": sentences[:1], "of": 1})
    assert wc4.JUDGED_KEY not in plain.to_dict()
    assert wc4.DescriptionCheck.from_dict(plain.to_dict()) == plain


def test_a_planned_site_o23_leaves_out_and_a_record_beside_its_verified_text_are_refused(
    tmp_path: Path,
) -> None:
    from phase4 import wc4

    pilot, run, plan, who = _failed_chunk(tmp_path)
    C.cmd_judge_drops(run, apply=True)
    C.cmd_build(run, first_batch=wc4.FIRST_BATCH)
    outcome = next(
        o for b in read_jsonl(plan) for o in b["outcomes"] if o["site_id"] == who["wrong"]
    )
    raw, text = outcome["raw_data"], outcome["description"]
    marking = outcome["evidence"]["marking"]["old"]
    assert wc4.wc_problems(text, raw, marking=marking) == []
    check = raw[wc4.CHECK_KEY]
    beside = {**raw, wc4.CHECK_KEY: {**check, "verified_sha256": check["desc_sha256"]}}
    assert any("beside the verified text unchanged" in p for p in wc4.wc_problems(text, beside))
    unnamed = {**raw, wc4.CHECK_KEY: {k: v for k, v in check.items() if k != wc4.JUDGED_KEY}}
    assert any("without the O23 record" in p for p in wc4.wc_problems(text, unnamed))
    # a site O23 leaves out that a plan writes all the same
    path = run / "judge" / C.O23_FILE
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**record, "excluded": [who["wrong"]]}), encoding="utf-8")
    with pytest.raises(C.WcRunError, match="is planned, decision O23 leaves it out"):
        C.pilot_approval([pilot, plan])
