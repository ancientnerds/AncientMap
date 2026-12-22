"""The second part of the text machinery of 2026-12-21: a flawed text is replaced by a new, judged one
(decision O34), a text copied from a pinned article is judged on that article (O33), a check record a
judge shortened is a check record (lane E), and a dispute text keeps both positions after a judge.

Whole runs by their commands up to the gate, the writer and the acceptance, on the fixtures of
`wn_o32_fixtures`, `wn_fixtures` and `enrich_fixtures`. Nothing here opens a socket, calls a model or
touches a database.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
for _path in (REPO / "scripts" / "remediation", REPO / "output" / "remediation" / "tools"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from phase3.run import read_jsonl  # noqa: E402
from phase4 import wc4 as WC4  # noqa: E402
from wc import answers as A  # noqa: E402
from wc import cli  # noqa: E402
from wc import enrich as E  # noqa: E402
from wc import prompts as P  # noqa: E402
from wc import prompts_o32 as P3  # noqa: E402
from wc import prompts_pinned as PP  # noqa: E402
from wc import prompts_sonnet as P2  # noqa: E402
from wc import repair as R  # noqa: E402

from tests.remediation import enrich_fixtures as EF  # noqa: E402
from tests.remediation import phase4_write_fixtures as PFX  # noqa: E402
from tests.remediation import test_wn_write as WNW  # noqa: E402 - the gate as its tests call it
from tests.remediation import wc_fixtures as FX  # noqa: E402
from tests.remediation import wn_fixtures as WX  # noqa: E402
from tests.remediation import wn_o32_fixtures as OX  # noqa: E402
from tests.remediation.test_enrich_write import api_history  # noqa: E402,F401 - a fixture
from tests.remediation.test_wn_write import lane_n_history  # noqa: E402,F401 - a fixture
from tests.remediation.wc_fixtures import OH, M, wiki_cache  # noqa: E402,F401 - autouse fixture

W4 = PFX.W4
#: Pinned 2026-12-22, before any run was exported under them (as `test_wn_o32.PINS`).
PINS: dict[str, str] = {
    "ORIGIN": "d14ff41e36f7dcfb2f9fd611dd90b4f71cb6844832d2e51cbc282f1e68312b75",
    "SOURCE_LINE": "75aaee65606c5a99e36b9c729a211e10afe741ee70227f415300f1034ee44269",
    "RULE": "bf66e287dde6e4c135395f9f0d934383fb4661b40c2df6e933b8367a1561ae93",
    "REVIEW_HEAD": "93bf04af0a5901925bd77d680b874423bb431b07e60f700ad87ded7f46c077b0",
    "REVIEW_TAIL": "b270d78f5de76b6c8e8c2b7777273866734bb1492dc19c1314fb13ab7cbb40da",
    "REVIEW_LINE": "ca953e3835e5d73aa8ffbdd2da76c39f1cdc05fa8619c73a17045130bd82e47e",
    "REVIEW_READ": "4076ad361d11921639f0d7bba7ff1a00217be12dcb0ecdf3fdc383aa62a05bb0",
    "WEB_LINE": "3d122974d3fdf936286610567571aaa1515c02e0be594860622210c6bd9255a2",
    "CHECK_QUESTION": "7202a5e931870a2bc0f3d07c97929c8e9d2a515ca583423439a0551a2c76bc7f",
    "CHECK_QUESTION_ADVERSARIAL": "01065d47397181445eb3d34cb2144e0e5462448bbc1c62d0de2bee83aef711a4",
    "VERIFY_QUESTION": "a34218b029e22892701bf68e1a9b0ee6ca68484feaf23922d4ab3fbc1ccbb995",
    "JUDGE_QUESTION": "c518a2125ed678db3b1d6d40aa908e9bb74ef2511ebf4976af6c0d05318e74c1",
    "CHECK_BRIEF": "b4526e5556e40cee8a4ab9d9b20c4478e3b97bd2195ad2fd8f936d2bb60bcf8b",
    "VERIFY_BRIEF": "7681bfdf508bc14e80b9b9b41d0d2904faa6b5fa1ed090103ea48239bade136c",
    "JUDGE_BRIEF": "20064d1bf3a92b5e4aead9c4ba4785a83e996b7d666344100a1170c8f247daef",
    "REPLACES": "281ab54f1ad490cf416c86b861c92885706025217f589a84e3b8e444226ffc6c",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_new_texts_are_pinned() -> None:
    texts = {
        name: getattr(PP, name)
        for name in (
            "ORIGIN", "SOURCE_LINE", "RULE", "REVIEW_HEAD", "REVIEW_TAIL", "REVIEW_LINE",
            "REVIEW_READ", "WEB_LINE", "CHECK_QUESTION", "CHECK_QUESTION_ADVERSARIAL",
            "VERIFY_QUESTION", "JUDGE_QUESTION", "CHECK_BRIEF", "VERIFY_BRIEF", "JUDGE_BRIEF",
        )
    } | {"REPLACES": P3.REPLACES}  # fmt: skip
    assert {name: _sha(text) for name, text in texts.items()} == PINS


# ------------------------------------------------------------------------------ the review's findings
MARCH, WEB, FEW, SHORT = FX.SITE_A, WX.SITE_N, FX.SITE_B, FX.SITE_C
OLD_RAW = FX.legacy_raw(FX.TEXT_A)
#: Four sentences, the second with a finding: three stand, one more than the new text will have.
TEXT_FEW = f"{FX.TEXT_A} The complex keeps three carved blocks in its western court today."


def finding(
    site_id: str, text: str, bad: Mapping[int, tuple[str, str]], *, coherent: bool = True
) -> dict[str, Any]:
    """A row of `site_review/run.py findings`: `bad` maps a sentence number to its reason and quote."""
    sentences = WC4.checked_sentences(text)
    parts = [
        {"n": n, "status": "bad", "why": why, "quote": quote, "detail": "seen in the article",
         "searched": "", "text": sentences[n - 1]}
        for n, (why, quote) in bad.items()
    ]  # fmt: skip
    if not parts:
        parts = [{"status": "bad", "coherent": coherent, "detail": "two texts in one"}]
    return {
        "site_id": site_id, "name": "Tarxien Temples", "round": 1, "at": "2026-12-21T20:00:00+00:00",
        "aspect": "description", "status": "bad", "coherent": coherent,
        "detail": "two texts in one" if not coherent else "", "findings": parts,
    }  # fmt: skip


def _findings(path: Path, *rows: Mapping[str, Any]) -> Path:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def _review(path: Path, texts: Mapping[str, str]) -> Path:
    """The site review's own file (`REVIEW.jsonl`): which text each site's review read, by its sha256."""
    return _findings(
        path,
        *({"site_id": site, "round": 1, "description_sha256": M.text_sha256(text)}
          for site, text in texts.items()),
    )  # fmt: skip


def _web_pair(root: Path) -> tuple[str, dict[str, Any]]:
    """A lane-N text of the first contract, as it stands in production."""
    plan = WX.build_wn_run(root, [WX.wn_row(WEB)], {WEB: WX.good(WEB)})[1]
    (outcome,) = read_jsonl(plan)[0]["outcomes"]
    return outcome["description"], outcome["raw_data"]


def _start(root: Path, name: str, rows: Sequence[Mapping[str, Any]]) -> Path:
    run = root / "runs" / name
    run.mkdir(parents=True)
    cli.cmd_read(run, runner=FX.ReadRunner(rows))
    return run


def _replace_export(root: Path, run: Path, listing: Path, **extra: Any) -> Path:
    handoff = root / "handoff" / f"{run.name}-w"
    options: dict[str, Any] = {
        "batch_size": 5, "exclude": None, "after": [], "pilot": None, "seed": None, "wn": True,
        "sites": listing, "replace": listing.with_name(listing.name + cli.REASONS_SUFFIX),
    }  # fmt: skip
    cli.cmd_export(run, handoff, **{**options, **extra})
    return handoff


def build_replacements(root: Path) -> dict[str, Any]:
    """The first run of `chain`: read, listed, written, verified, judged and built."""
    web_text, web_raw = _web_pair(root / "before")
    rows = [
        FX.row(MARCH, FX.TEXT_A, raw_data=OLD_RAW),
        FX.row(WEB, web_text, raw_data=web_raw),
        FX.row(FEW, TEXT_FEW, raw_data=FX.legacy_raw(TEXT_FEW)),
        FX.row(SHORT, WX.P4_TEXT, raw_data=WX.p4_site_raw()),
    ]
    run = _start(root, "wn-replace", rows)
    found = _findings(
        root / "findings.jsonl",
        finding(MARCH, FX.TEXT_A, {2: ("contradicted", "They date to approximately 3150 BC.")}),
        finding(WEB, web_text, {3: ("unsupported", "")}),
        finding(FEW, TEXT_FEW, {2: ("contradicted", "They date to approximately 3150 BC.")}),
    )
    review = _review(root / "REVIEW.jsonl", {MARCH: FX.TEXT_A, WEB: web_text, FEW: TEXT_FEW})
    listing = root / "replace.txt"
    listed = cli.cmd_replace_sites(run, found, listing, review=review, thin=True)
    handoff = _replace_export(root, run, listing)
    asked = [MARCH, WEB, FEW, SHORT]
    OX.record(run, handoff, {s: OX.draft(s, *OX.four()) for s in asked}, cli.check_role(run))
    cli.cmd_import(run, handoff, client=FX.FakeClient(OX.PAGES), pace=0.0)
    OX.verify(
        root,
        run,
        lambda s, k: OX.verdicts(s, k, {2: ("WRONG", OX.S2_BOTH)} if s == WEB else None),
    )
    cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    taken = {MARCH: {4: "UNSUPPORTED"}, FEW: {3: "UNSUPPORTED", 4: "UNSUPPORTED"}}
    OX.judge(root, run, lambda s, k, d: OX.judged(s, k, taken.get(s), dropped=d))
    drops = cli.cmd_judge_drops(run, apply=True)
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    return {"root": root, "rows": rows, "run": run, "listing": listing, "listed": listed,
            "drops": drops, "built": built, "handoff": handoff, "found": found, "review": review}  # fmt: skip


@pytest.fixture(scope="module")
def chain(tmp_path_factory) -> dict[str, Any]:
    """Four texts on the page: MARCH (lane L, one bad sentence of three) is replaced and loses one new
    sentence to the judge; WEB (lane N, one bad of three) is doubted, repaired and replaced; SHORT (a
    lane-W text under 300 characters) is replaced; FEW (lane L, one bad of four) gets a text
    the judge leaves with two sentences against its three sound ones: the old one stays."""
    root = tmp_path_factory.mktemp("o34")
    cache = root / "wiki_cache"
    cache.mkdir()
    (cache / "INDEX.jsonl").write_text("", encoding="utf-8")
    patch = pytest.MonkeyPatch()
    patch.setattr(cli, "WIKI_CACHE", cache)
    first = build_replacements(root)
    run = first["run"]
    repaired = OX.revise(
        root, "wn-replace-r1", [run], R.VERIFY,
        {WEB: OX.repair(WEB, OX.change(2, "revise", OX.S2_BOTH, OX.Q_DATE, OX.Q_OLDER))},
    )  # fmt: skip
    OX.verify(root, repaired, OX.verdicts)
    cli.cmd_build(repaired, first_batch=WC4.FIRST_BATCH + 1)
    OX.judge(root, repaired, lambda s, k, d: OX.judged(s, k, dropped=d))
    cli.cmd_judge_drops(repaired, apply=True)
    cli.cmd_build(repaired, first_batch=WC4.FIRST_BATCH + 1)
    yield {
        **first, "repaired": repaired, "plans": [run / cli.PLAN_FILE, repaired / cli.PLAN_FILE],
    }  # fmt: skip
    patch.undo()


def _outcomes(plans: Sequence[Path]) -> dict[str, dict[str, Any]]:
    return {o["site_id"]: o for p in plans for batch in read_jsonl(p) for o in batch["outcomes"]}


def _db(rows: Sequence[Mapping[str, Any]]) -> PFX.FakeDb:
    return PFX.FakeDb(
        {r["id"]: PFX.Site(description=r["description"], raw_data=r["raw_data"]) for r in rows}
    )


# ------------------------------------------------------------------------------ O34: the replacement
def test_the_list_names_what_is_replaced_and_why(chain) -> None:
    listed = chain["listed"]
    assert listed["sites"] == 4 and listed["by_marking"] == {"L": 2, "phase4": 1, "web": 1}
    reasons = {r["site_id"]: r for r in read_jsonl(chain["root"] / "replace.txt.reasons.jsonl")}
    assert reasons[MARCH]["flawed"] == [2] and reasons[FEW]["flawed"] == [2]
    assert reasons[SHORT]["reason"] == "under 300 characters"
    assert "a review noted 1 of its 3 sentences (contradicted)" in reasons[MARCH]["reason"]


def test_the_writer_sees_the_old_text_and_the_bar_it_has_to_pass(chain) -> None:
    prompts = {
        line["label"]: (chain["handoff"] / line["prompt_path"]).read_text(encoding="utf-8")
        for line in OH.manifest(chain["handoff"])
    }
    for text in prompts.values():
        assert "YOUR TEXT WOULD REPLACE ONE THAT IS ON THE PAGE NOW" in text
        assert "An earlier text of this database, sentence by sentence:" in text
    assert FX.SENTENCES_A[1] in prompts[MARCH]
    assert "at least 2 of your sentences stand" in prompts[MARCH]
    assert "Sentences of the old text without a finding: 2." in prompts[MARCH]
    assert "at least 3 of your sentences stand" in prompts[FEW]
    assert "Sentences of the old text without a finding: 3." in prompts[FEW]


def test_an_old_text_with_nothing_sound_is_not_told_as_two_sound_sentences() -> None:
    record = WC4.replaced_record("a review noted all", of=3, flawed=[1, 2, 3])
    told = cli.L.replaces_block(record)
    assert "at least 2 of your sentences stand" in told
    assert "Sentences of the old text without a finding: 0." in told


def test_the_old_text_stays_where_the_new_one_has_fewer_sound_sentences(chain) -> None:
    assert chain["built"]["not_planned"] == {cli.O32_FEWER: [FEW], cli.O32_TO_REPAIR: [WEB]}
    assert [(e["site_id"], e["why"]) for e in chain["drops"]["excluded"]] == [(FEW, cli.O32_FEWER)]
    assert set(_outcomes(chain["plans"])) == {MARCH, WEB, SHORT}


def test_the_new_text_is_lane_ns_and_its_evidence_names_the_old_one(chain) -> None:
    for site, outcome in _outcomes(chain["plans"]).items():
        evidence, raw = outcome["evidence"], outcome["raw_data"]
        assert evidence["decision"] == WC4.EVIDENCE_DECISION_REPLACE
        assert evidence["marking"]["old"] == {MARCH: "L", WEB: "web", SHORT: "phase4"}[site]
        assert evidence["checked"] == next(
            r["description"] for r in chain["rows"] if r["id"] == site
        )
        assert raw[M.PROVENANCE_KEY]["lane"] == "N"
        assert raw[M.PROVENANCE_KEY]["ai_system"] == M.ai_system_for([OX.MODEL])
        assert raw[WC4.CHECK_KEY]["judged"]["decision"] == WC4.O32_DECISION
        assert raw[M.CITATIONS_KEY]  # the new text's sources


def _argv(chain, tmp_path: Path) -> list[str]:
    argv = ["--group", "WC", "--apply-root", str(tmp_path / "apply")]
    for plan in chain["plans"]:
        argv += ["--wc-plan", str(plan)]
    return argv


def test_the_write_is_one_journalled_change_old_to_new_and_is_accepted(
    chain,
    tmp_path,
    capsys,
    monkeypatch,
    lane_n_history,  # noqa: F811
) -> None:
    monkeypatch.setattr(WNW.G, "LANE_N_REPO", Path(lane_n_history["repo"]))
    db = _db(chain["rows"])
    argv = _argv(chain, tmp_path)
    assert WNW._gate(argv, runner=db) == 0
    assert "rows planned: 6 | refused by rule: {}" in capsys.readouterr().out
    assert WNW._gate([*argv, "--rehearse"], runner=db) == 0 and not db.journal
    assert db.sites[MARCH].description == FX.TEXT_A
    assert WNW._gate([*argv, "--apply", "--step", "100"], runner=db) == 0
    assert WC4.strip_markers(db.sites[MARCH].description) == " ".join([OX.S1, OX.S2, OX.S3])
    assert WC4.strip_markers(db.sites[WEB].description) == " ".join(
        [OX.S1, OX.S2_BOTH, OX.S3, OX.S4]
    )
    assert db.sites[FEW].description == TEXT_FEW
    accepted = WNW._accept_output(
        tmp_path,
        capsys,
        monkeypatch,
        WNW._production(db, tmp_path / "apply" / WNW.G.LANE_PLAN_FILE),
    )
    assert "RESULT: 0 deviation(s)" in accepted
    assert "re-checked 3 written site(s) against their journal evidence" in accepted


def _rows_of(chain, site: str, change: Any = None) -> list[Any]:
    """The plan rows of one replaced site, its outcome changed first when `change` is given."""
    batches, outcomes = W4.load_wc_plan(chain["plans"])
    batch = next(b for b in batches if site in outcomes[b.batch_id])
    outcome = outcomes[batch.batch_id][site]
    if change is not None:
        changed = json.loads(json.dumps(outcome.to_dict()))
        change(changed)
        outcome = WC4.WcOutcome.from_dict(changed)
    live = {
        r["id"]: {"description": r["description"], "raw_data": r["raw_data"]} for r in chain["rows"]
    }
    plan = W4.plan_wc(batch, outcomes={batch.batch_id: {**outcomes[batch.batch_id], site: outcome}},
                      live=live)  # fmt: skip
    return [row for row in plan.rows if row.site_id == site]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda o: o["evidence"]["marking"].pop("replaced"), "disagree on whether a text was replaced"),
        (lambda o: o["evidence"]["marking"]["replaced"].update(flawed=[], of=3), None),
        (lambda o: o["evidence"]["marking"]["replaced"].update(of=4), "not that of the checked text"),
        (lambda o: o["evidence"]["marking"]["replaced"].update(flawed=[9]), "the findings name"),
        (lambda o: o["raw_data"]["_description_provenance"].update(lane="L"), "does not read"),
        (lambda o: o["evidence"].pop("judge"), "judge"),
    ],
)  # fmt: skip
def test_the_writer_holds_a_replacement_to_the_decision(chain, change, message) -> None:
    if message is None:  # three judged sentences may replace three sound ones
        W4.validate_rows(W4.Group.WC, _rows_of(chain, MARCH, change))
        return
    with pytest.raises((W4.W.WriteRefused, WC4.WcError, ValueError), match=message):
        W4.validate_rows(W4.Group.WC, _rows_of(chain, MARCH, change))


def test_fewer_judged_sentences_than_sound_old_ones_are_refused_by_the_writer(chain) -> None:
    outcome = _outcomes(chain["plans"])[MARCH]
    evidence = json.loads(json.dumps(outcome["evidence"]))
    evidence["checked"] += " One more. And one more."
    evidence["marking"]["replaced"]["of"] = 5
    (problem,) = WC4.replacement_problems(evidence, outcome["description"])
    assert "3 judged sentence(s) replace a text with 4 sentence(s) without a finding" in problem
    assert WC4.replacement_problems(outcome["evidence"], None) == [
        "a replacement leaves the site with a text (O34)"
    ]


def test_the_sql_holds_a_replacement_to_lane_n_and_to_a_text() -> None:
    sql = "\n".join(W4._wc_invariants("x"))
    assert "CASE CASE WHEN (p.evidence -> 'marking') ? 'replaced' THEN 'web'" in sql
    assert (
        "OR ((p.evidence -> 'marking') ? 'replaced' AND (u.description IS NULL\n"
        "            OR (u.raw_data ? '_description_provenance') IS NOT TRUE))"
    ) in sql


def test_a_replaced_chunk_is_rehearsed_written_and_its_edited_statement_stopped(
    chain, tmp_path
) -> None:
    batches, outcomes = W4.load_wc_plan(chain["plans"])
    batch = batches[0]
    live = {
        r["id"]: {"description": r["description"], "raw_data": r["raw_data"]} for r in chain["rows"]
    }
    plan = W4.plan_wc(batch, outcomes=outcomes, live=live)
    chunk, out = W4.chunk_for(plan), tmp_path / "apply"
    W4.write_plan_files(out, plan, chunk)
    db = _db(chain["rows"])
    assert W4.apply_chunk(chunk, out=out, rehearse=True, runner=db).ok and not db.journal
    sql = W4.render_apply(chunk, rehearse=True)
    with pytest.raises(PFX.PsqlError, match="invariant 6"):
        db(sql.replace('"lane": "N"', '"lane": "W"'), host="test")
    outcome = W4.apply_chunk(chunk, out=out, rehearse=False, runner=db)
    assert outcome.ok and outcome.written == len(plan.rows) == 4
    for site_id, result in outcomes[batch.batch_id].items():
        site = db.sites[site_id]
        assert (site.description, site.raw_data) == (result.description, result.raw_data)


def test_a_replacement_run_says_why_and_never_guesses(chain, tmp_path) -> None:
    run = _start(tmp_path, "wn-x", chain["rows"])
    listing, reasons = tmp_path / "l.txt", tmp_path / ("l.txt" + cli.REASONS_SUFFIX)
    rows = {r["site_id"]: r for r in read_jsonl(chain["root"] / "replace.txt.reasons.jsonl")}
    listing.write_text(f"{MARCH}\n{WEB}\n", encoding="utf-8")
    _findings(reasons, rows[MARCH])
    with pytest.raises(cli.WcRunError, match="no reason for 1 listed site"):
        _replace_export(tmp_path, run, listing)
    with pytest.raises(cli.WcRunError, match="--wn --sites F with it"):
        _replace_export(tmp_path, run, listing, wn=False)
    with pytest.raises(cli.WcRunError, match="--wn --sites F with it"):
        _replace_export(tmp_path, run, listing, wn_contract=1)
    _findings(reasons, rows[MARCH], rows[MARCH])
    with pytest.raises(cli.WcRunError, match="has two rows"):
        _replace_export(tmp_path, run, listing)
    _findings(reasons, {**rows[MARCH], "more": 1}, rows[WEB])
    with pytest.raises(cli.WcRunError, match="not a reason to replace a text"):
        _replace_export(tmp_path, run, listing)
    # a text that moved since the reason was written is not the one it speaks of
    _findings(reasons, {**rows[MARCH], "desc_sha256": "a" * 64}, rows[WEB])
    _replace_export(tmp_path, run, listing)
    population = json.loads((run / cli.POPULATION_FILE).read_text(encoding="utf-8"))
    assert population["listed"] == {"text-changed-since": [MARCH]} and population["asked"] == 1
    assert population["replace"]["sha256"] == hashlib.sha256(reasons.read_bytes()).hexdigest()


def _long(raw: Any) -> str:
    return " ".join(f"The complex keeps {n} carved blocks in its western court today." for n in raw)


def test_a_text_that_does_not_read_as_one_has_no_sentence_that_stands(tmp_path) -> None:
    """A long Wikipedia-based text is repaired sentence by sentence while one of them stands; one that
    never says what the site is has none, and is replaced like a text of lane L."""
    blocks = ", ".join(f"a carved block with {n} spirals" for n in range(10, 20))
    long = WX.P4_TEXT.replace("in 1915 [1].", f"in 1915, who found {blocks} [1].")
    assert not E.is_thin(long)
    raw = WX.p4_site_raw(long)
    rows = [FX.row(site, long, raw_data=raw) for site in (WEB, SHORT)]
    rows.append(FX.row(MARCH, FX.TEXT_A, raw_data=OLD_RAW))
    run = _start(tmp_path, "wn-whole", rows)
    found = _findings(
        tmp_path / "f.jsonl",
        finding(WEB, long, {}, coherent=False),
        finding(SHORT, long, {1: ("stale", "q")}),
        finding(MARCH, FX.TEXT_A, {}, coherent=False),
    )
    review = _review(tmp_path / "R.jsonl", {WEB: long, SHORT: long, MARCH: FX.TEXT_A})
    report = cli.cmd_replace_sites(run, found, tmp_path / "out.txt", review=review)
    assert report["by_marking"] == {"L": 1, "phase4": 1}
    assert report["refused"] == {"phase4-text": [SHORT]}
    rows_of = {r["site_id"]: r for r in read_jsonl(tmp_path / "out.txt.reasons.jsonl")}
    assert rows_of[WEB]["flawed"] == rows_of[MARCH]["flawed"] == [1, 2, 3]
    assert rows_of[WEB]["reason"] == "the text does not read as one (two texts in one)"


def test_what_is_not_replaced_is_named(tmp_path) -> None:
    many = _long(range(10, 22))
    unclaimed = _long(range(10, 16))
    empty = FX.SITE_D
    rows = [
        FX.row(MARCH, many, raw_data=FX.legacy_raw(many)),
        FX.row(FEW, unclaimed, raw_data=None, snapshot=unclaimed),
        WX.wn_row(empty),
    ]
    run = _start(tmp_path, "wn-y", rows)
    found = _findings(
        tmp_path / "f.jsonl",
        finding(MARCH, many, {1: ("stale", "q")}),
        finding(FEW, unclaimed, {1: ("stale", "q")}),
        {**finding(SHORT, many, {1: ("stale", "q")})},
    )
    review = _review(tmp_path / "R.jsonl", {MARCH: many, FEW: unclaimed, SHORT: many})
    report = cli.cmd_replace_sites(run, found, tmp_path / "out.txt", review=review)
    assert report["sites"] == 0
    assert report["refused"] == {"too-many-sound-sentences": [MARCH], "unclaimed-text": [FEW]}
    assert report["findings_left_out"] == {"no-text-to-check": 1}


# ------------------------------------------------------------------------------ O33: the pinned article
def _pinned_run(
    root: Path, answers: Mapping[str, str], *, defects: bool = False, name: str = "wcl-o33"
) -> tuple[Path, Path]:
    rows = [EF.p4_row(site) for site in answers]
    run = _start(root, name, rows)
    listing, report = root / f"{name}.txt", None
    if defects:
        found = _findings(
            root / "f.jsonl",
            *(
                finding(s, WX.P4_TEXT, {2: ("contradicted", "They date to about 3600 BC.")})
                for s in answers
            ),
        )
        review = _review(root / "R.jsonl", dict.fromkeys(answers, WX.P4_TEXT))
        cli.cmd_review_defects(run, found, root / "d.jsonl", review=review)
        cli.cmd_defect_sites(run, [root / "d.jsonl"], listing)
        report = listing.with_name(listing.name + ".report.json")
    else:
        listing.write_text("".join(f"{s}\n" for s in answers), encoding="utf-8")
    handoff = root / "handoff" / f"{name}-c"
    cli.cmd_export(
        run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None, sites=listing,
        defects=report,
    )  # fmt: skip
    OX.record(run, handoff, answers, cli.check_role(run))
    cli.cmd_import(run, handoff, client=FX.FakeClient(OX.PAGES), pace=0.0)
    return run, handoff


ONE, TWO, THREE = EF.SITE_W, FX.SITE_B, FX.SITE_C
OLDER = OX.Q_OLDER
FOUND = {"url": OLDER["url"], "quote": OLDER["quote"]}  #: the same quote as a verifier gives it


def _checked(site: str, second: Mapping[str, Any]) -> str:
    return FX.answer(site, [FX.keep(1, FX.Q_COMPLEX), second, FX.keep(3, FX.Q_ZAMMIT)])


def _lost(n: int) -> dict[str, Any]:
    return FX.drop(n, "referent-lost")


def _prompts(handoff: Path) -> dict[str, str]:
    return {
        line["label"]: (handoff / line["prompt_path"]).read_text(encoding="utf-8")
        for line in OH.manifest(handoff)
    }


def test_the_question_says_what_was_noted_and_claims_no_web_check(tmp_path) -> None:
    kept = _checked(ONE, FX.keep(2, FX.Q_DATE))
    run, handoff = _pinned_run(tmp_path, {ONE: kept}, defects=True)
    text = _prompts(handoff)[ONE]
    assert PP.ORIGIN in text and "THE RULE FOR THIS TEXT" in text and PP.REVIEW_HEAD in text
    assert 'S2: contradicted: seen in the article - it read: "They date to about 3600 BC."' in text
    assert "web check found" not in text and P2.DEFECTS_HEAD not in text
    source = M.Provenance.from_dict(
        WX.p4_site_raw()[M.PROVENANCE_KEY]
    ).sources[0]  # fmt: skip
    assert f"- {source.url} (revision {source.revid}, read {source.rev_timestamp})" in text
    (batch,) = {line["batch_id"] for line in OH.manifest(handoff)}
    assert PP.BRIEF_NOTE in cli.brief(run, handoff, batch)
    assert json.loads((run / cli.POPULATION_FILE).read_text(encoding="utf-8"))["rule"] == "O33"


def test_a_claim_a_web_check_reported_is_told_as_one_under_the_rule(tmp_path) -> None:
    """A card run's line keeps its page and quote; its old frame ("keep it only if reputable sources
    support every claim") is not this text's rule."""
    run = _start(tmp_path, "wcl-web", [EF.p4_row(ONE)])
    line = {
        "basis": "W", "candidates": ["S2"], "claim": "They date to 3600 BC", "mapped_by": "m",
        "desc_sha256": M.text_sha256(WX.P4_TEXT), "name": "Tarxien Temples", "owner_lane": "WA",
        "proven": True, "quote": "near 3150 BC", "quote_outcome": "found", "run": "wb-x",
        "sentence": 2, "sentence_text": WX.P4_SENTENCES[1], "site_id": ONE, "stage": "verify",
        "url": OX.REGISTER, "verifier": "v",
    }  # fmt: skip
    listing = tmp_path / "l.txt"
    cli.cmd_defect_sites(run, [_findings(tmp_path / "d.jsonl", line)], listing)
    handoff = tmp_path / "h"
    cli.cmd_export(
        run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None, sites=listing,
        defects=listing.with_name("l.txt.report.json"),
    )  # fmt: skip
    text = _prompts(handoff)[ONE]
    assert PP.REVIEW_HEAD in text and P2.DEFECTS_HEAD not in text and P2.DEFECTS_TAIL not in text
    assert (
        f'S2: a web check took this claim to be contradicted: "They date to 3600 BC" - page '
        f'{OX.REGISTER} says: "near 3150 BC" (code found this quote on that page)'
    ) in text


def test_an_old_list_run_is_asked_as_it_was(tmp_path) -> None:
    run = _start(tmp_path, "wcl-old", [EF.p4_row(ONE)])
    listing = tmp_path / "l.txt"
    listing.write_text(f"{ONE}\n", encoding="utf-8")
    handoff = tmp_path / "h"
    cli.cmd_export(
        run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None, sites=listing,
        list_rule=None,
    )  # fmt: skip
    assert P2.ORIGINS["phase4"] in _prompts(handoff)[ONE]
    assert PP.BRIEF_NOTE not in cli.brief(run, handoff, OH.manifest(handoff)[0]["batch_id"])
    assert "rule" not in json.loads((run / cli.POPULATION_FILE).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("item", "message"),
    [
        (FX.drop(1, "unsupported"), "the pinned article carries this text"),
        (FX.drop(1, "contradicted"), "give the quote that shows it"),
        (FX.drop(1, "other-place"), "give the quote that shows it"),
        (FX.drop(1, "referent-lost", FX.Q_DATE), "'referent-lost' none"),
    ],
)
def test_a_drop_needs_one_of_the_three_reasons(item, message: str) -> None:
    with pytest.raises(A.AnswerError, match=message):
        A.parse_sentence(item, "It has four structures.", trims=False, pinned=True)


def _verify(root: Path, run: Path, number: int, answer: Any) -> dict[str, Any]:
    handoff = root / "handoff" / f"{run.name}-v{number}"
    cli.cmd_verify_export(run, handoff, batch_size=5)
    shown = cli._verify_round_of(run, handoff)["shown"]
    OX.record(run, handoff, {s: answer(s, len(k)) for s, k in shown.items()}, cli.verify_role(run))
    return cli.cmd_verify_import(run, handoff, client=FX.FakeClient(OX.PAGES), pace=0.0)


FOUR, FIVE = WX.SITE_BLANK, WX.SITE_EMPTY


@pytest.fixture(scope="module")
def pinned(tmp_path_factory) -> dict[str, Any]:
    """Five lane-W texts under the rule: ONE loses S2 to a found contradiction and S3 to a verifier who
    quotes one; TWO meets a verifier whose quote is on no page: whole; THREE is called incoherent with
    no sentence named: not written; FOUR loses S2 because its referent is gone; FIVE's contradiction
    is on no page: asked again, and then not written."""
    root = tmp_path_factory.mktemp("o33")
    cache = root / "wiki_cache"
    cache.mkdir()
    (cache / "INDEX.jsonl").write_text("", encoding="utf-8")
    patch = pytest.MonkeyPatch()
    patch.setattr(cli, "WIKI_CACHE", cache)
    whole = FX.keep(2, FX.Q_DATE)
    nowhere = _checked(FIVE, FX.drop(2, "contradicted", OX.Q_NOWHERE))
    run, handoff = _pinned_run(
        root,
        {
            ONE: _checked(ONE, FX.drop(2, "contradicted", OLDER)),
            TWO: _checked(TWO, whole),
            THREE: _checked(THREE, whole),
            FOUR: _checked(FOUR, _lost(2)),
            FIVE: nowhere,
        },
    )
    again = root / "handoff" / "reask"
    cli.cmd_export_reask(run, again, batch_size=5)
    reasked = {line["label"] for line in OH.manifest(again)}
    OX.record(
        run,
        again,
        {FIVE: FX.answer(FIVE, [FX.drop(2, "contradicted", OX.Q_NOWHERE)])},
        cli.check_role(run),
    )
    cli.cmd_import(run, again, client=FX.FakeClient(OX.PAGES), pace=0.0)

    def first(site: str, kept: int) -> str:
        if site == ONE:
            return FX.verification(site, ["SUPPORTED", "WRONG"], quote=FOUND)
        if site == TWO:
            return FX.verification(site, ["SUPPORTED", "UNSUPPORTED", "WRONG"])
        return FX.verification(site, ["SUPPORTED"] * kept, coherent=site != THREE)

    _verify(root, run, 1, first)
    _verify(root, run, 2, lambda s, k: FX.verification(s, ["SUPPORTED"] * k))
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH + 5)
    yield {"root": root, "run": run, "built": built, "reasked": reasked, "handoff": handoff,
           "plan": run / cli.PLAN_FILE}  # fmt: skip
    patch.undo()


def test_only_a_proven_reason_takes_a_sentence_from_a_pinned_text(pinned) -> None:
    assert pinned["reasked"] == {
        FIVE
    }  # a contradiction whose quote is on no page counts for nothing
    assert pinned["built"]["not_planned"] == {
        cli.UNPROVEN_DROP: sorted([THREE, FIVE]), "unchanged": [TWO],
    }  # fmt: skip
    outcomes = _outcomes([pinned["plan"]])
    kept = {s: [d["n"] for d in o["evidence"]["sentences"] if d["verdict"] != "DROP"]
            for s, o in outcomes.items()}  # fmt: skip
    assert kept == {ONE: [1], FOUR: [1, 3]}
    for outcome in outcomes.values():
        assert outcome["evidence"]["decision"] == WC4.EVIDENCE_DECISION_PINNED
        provenance = outcome["raw_data"][M.PROVENANCE_KEY]
        assert provenance["lane"] == "W"
        assert len(provenance["sentences"]) == outcome["evidence"]["kept"]
    reasons = {d["n"]: d["reason"] for d in outcomes[ONE]["evidence"]["sentences"]}
    assert reasons == {1: None, 2: "contradicted", 3: "verify-wrong"}


def test_the_build_names_what_a_reader_has_to_look_at(pinned) -> None:
    """A referent only one agent missed; and FIVE and THREE lost nothing proven, so no list asks again."""
    look = pinned["built"]["pinned"]
    assert look["proven_but_unwritten"] == []
    assert look["referent_lost"] == {
        FOUR: [{"n": 2, "sentence": WX.P4_SENTENCES[1], "before": WX.P4_SENTENCES[0],
                "note": json.loads(_checked(FOUR, _lost(2)))["sentences"][1]["note"]}]
    }  # fmt: skip


def test_a_proven_drop_beside_an_unfound_quote_is_named_for_a_new_run(tmp_path) -> None:
    second = FX.drop(2, "contradicted", OLDER)
    lost = FX.answer(ONE, [FX.keep(1, FX.Q_COMPLEX), second, FX.keep(3, OX.Q_NOWHERE)])
    run, _ = _pinned_run(tmp_path, {ONE: lost})
    again = tmp_path / "handoff" / "reask"
    cli.cmd_export_reask(run, again, batch_size=5)
    OX.record(run, again, {ONE: FX.answer(ONE, [FX.keep(3, OX.Q_NOWHERE)])}, cli.check_role(run))
    cli.cmd_import(run, again, client=FX.FakeClient(OX.PAGES), pace=0.0)
    _verify(tmp_path, run, 1, lambda s, k: FX.verification(s, ["SUPPORTED"] * k))
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    assert built["not_planned"] == {cli.UNPROVEN_DROP: [ONE]}
    assert built["pinned"]["proven_but_unwritten"] == [ONE]


def test_a_site_a_reader_holds_back_is_not_written(pinned, tmp_path) -> None:
    import shutil

    run = tmp_path / "runs" / pinned["run"].name
    shutil.copytree(pinned["run"], run)
    (run / cli.HOLD_FILE).write_text(f"{FOUR}\n", encoding="utf-8")
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH + 5)
    assert built["not_planned"][cli.HELD] == [FOUR]
    assert set(_outcomes([run / cli.PLAN_FILE])) == {ONE}
    assert built["pinned"] == {"referent_lost": {}, "proven_but_unwritten": []}
    # ONE lost two sentences to found contradictions: held back, its errors stay live and are named
    (run / cli.HOLD_FILE).write_text(f"{ONE}\n{FOUR}\n", encoding="utf-8")
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH + 5)
    assert built["not_planned"][cli.HELD] == sorted([ONE, FOUR])
    assert built["pinned"] == {"referent_lost": {}, "proven_but_unwritten": [ONE]}
    (run / cli.HOLD_FILE).write_text(f"{MARCH}\n", encoding="utf-8")
    with pytest.raises(cli.WcRunError, match="no site of the run"):
        cli.cmd_build(run, first_batch=WC4.FIRST_BATCH + 5)


def test_the_verifier_is_given_the_rule_and_the_article(pinned) -> None:
    text = _prompts(pinned["root"] / "handoff" / f"{pinned['run'].name}-v1")[ONE]
    assert "PINNED ARTICLE" in text and "UNSUPPORTED is not used for this text" in text
    brief = cli.verify_brief(
        pinned["run"], pinned["root"] / "handoff" / f"{pinned['run'].name}-v1", "verify-0001"
    )
    assert PP.BRIEF_NOTE in brief


def test_a_pinned_text_is_written_by_the_gate_after_the_wc_pilot(
    pinned, tmp_path, capsys, monkeypatch
) -> None:
    march = FX.row(MARCH, FX.TEXT_A, raw_data=OLD_RAW)
    keeps = [FX.keep(1, FX.Q_COMPLEX), FX.drop(2), FX.keep(3, FX.Q_ZAMMIT)]
    pilot = FX.build_run(tmp_path / "p", [march], {MARCH: FX.answer(MARCH, keeps)},
                         name="wc-pilot", first_batch=WC4.FIRST_BATCH + 9)[1]  # fmt: skip
    rows = [march, *(EF.p4_row(site) for site in (ONE, TWO, THREE, FOUR, FIVE))]
    db = _db(rows)
    argv = ["--group", "WC", "--wc-plan", str(pilot), "--wc-plan", str(pinned["plan"]),
            "--apply-root", str(tmp_path / "apply")]  # fmt: skip
    assert WNW._gate([*argv, "--apply", "--step", "100"], runner=db) == 0
    assert "refused by rule: {}" in capsys.readouterr().out
    assert WC4.strip_markers(db.sites[ONE].description) == WX.P4_SENTENCES[0]
    assert db.sites[THREE].description == WX.P4_TEXT == db.sites[FIVE].description
    accepted = WNW._accept_output(
        tmp_path, capsys, monkeypatch,
        WNW._production(db, tmp_path / "apply" / WNW.G.LANE_PLAN_FILE),
    )  # fmt: skip
    assert "RESULT: 0 deviation(s)" in accepted


def test_the_writer_refuses_a_drop_the_rule_does_not_know(pinned) -> None:
    outcome = _outcomes([pinned["plan"]])[ONE]
    assert WC4.pinned_problems(outcome["evidence"]) == []
    for n, change in (
        (2, {"reason": "unsupported"}),
        (2, {"reason": "unverified"}),
        (2, {"quotes": []}),
        (3, {"reason": "judge-unsupported"}),
    ):
        evidence = json.loads(json.dumps(outcome["evidence"]))
        evidence["sentences"][n - 1].update(change)
        assert WC4.pinned_problems(evidence), change


def test_a_judge_takes_from_a_pinned_text_only_what_a_found_quote_shows(pinned, tmp_path) -> None:
    import shutil

    run = tmp_path / "runs" / pinned["run"].name
    shutil.copytree(pinned["run"], run)
    handoff = tmp_path / "handoff" / "j"
    planned = set(_outcomes([run / cli.PLAN_FILE]))
    cli.cmd_judge_export(run, handoff, batch_size=5, sample=2, seed=1)
    text = _prompts(handoff)[FOUR]
    assert "PINNED ARTICLE" in text
    assert PP.BRIEF_NOTE in cli.judge_brief(run, handoff, OH.manifest(handoff)[0]["batch_id"])
    finals = cli._finals(run)
    objections = {FOUR: {1: "UNSUPPORTED", 2: "WRONG"}, ONE: {1: "UNSUPPORTED"}}
    answers = {}
    for line in OH.manifest(handoff):
        site = line["label"]
        kept, dropped = cli._judge_counts(finals[site])
        answers[site] = json.dumps(
            {k: v for k, v in json.loads(
                OX.judged(site, kept, objections.get(site), dropped=dropped)
            ).items() if k != "coherent_without"}
        )  # fmt: skip
    OX.record(run, handoff, answers, cli.ROLE_JUDGE)
    result = cli.cmd_judge_import(run, handoff, client=FX.FakeClient(OX.PAGES), pace=0.0)
    assert result["passed"] is False
    assert cli.cmd_judge_drops(run, apply=True)["sentences_dropped"] == {"judge-wrong": 1}
    cli.cmd_build(run, first_batch=WC4.FIRST_BATCH + 5)
    outcomes = _outcomes([run / cli.PLAN_FILE])
    assert set(outcomes) == planned and outcomes[FOUR]["evidence"]["kept"] == 1
    assert outcomes[ONE]["evidence"]["kept"] == 1


def test_the_reviews_defects_are_lines_a_list_run_takes(tmp_path) -> None:
    march = FX.row(MARCH, FX.TEXT_A, raw_data=OLD_RAW)
    run = _start(tmp_path, "wcl-d", [EF.p4_row(ONE), march])
    found = _findings(
        tmp_path / "f.jsonl",
        finding(ONE, WX.P4_TEXT, {2: ("stale", "They date to about 3600 BC."), 3: ("unsupported", "")}),
        finding(MARCH, WX.P4_TEXT, {1: ("stale", "x")}),
    )  # fmt: skip
    review = _review(tmp_path / "R.jsonl", {ONE: WX.P4_TEXT, MARCH: WX.P4_TEXT})
    report = cli.cmd_review_defects(run, found, tmp_path / "d.jsonl", review=review)
    assert (report["sites"], report["lines"]) == (1, 2)
    assert report["findings_left_out"] == {"text-changed-since": 1}
    lines = read_jsonl(tmp_path / "d.jsonl")
    assert all(set(line) == cli.DEFECT_KEYS for line in lines)
    assert [line["proven"] for line in lines] == [True, False]
    assert {line["owner_lane"] for line in lines} == {"WA"}
    only = tmp_path / "only.txt"
    only.write_text(f"{MARCH}\n", encoding="utf-8")
    with pytest.raises(cli.WcRunError, match="no finding about a live text"):
        cli.cmd_review_defects(run, found, tmp_path / "e.jsonl", review=review, only=only)


def test_a_finding_about_the_whole_text_holds_only_for_the_text_the_review_read(tmp_path) -> None:
    """It names no sentence, so nothing but the text's own hash can tell that the text was replaced."""
    rows = [FX.row(site, FX.TEXT_A, raw_data=OLD_RAW) for site in (MARCH, FEW)]
    run = _start(tmp_path, "wcl-e", rows)
    found = _findings(
        tmp_path / "f.jsonl", *(finding(s, FX.TEXT_A, {}, coherent=False) for s in (MARCH, FEW))
    )
    review = _review(tmp_path / "R.jsonl", {MARCH: WX.P4_TEXT, FEW: FX.TEXT_A})
    defects = cli.cmd_review_defects(run, found, tmp_path / "d.jsonl", review=review)
    assert defects["findings_left_out"] == {"text-changed-since": 1}
    assert [line["site_id"] for line in read_jsonl(tmp_path / "d.jsonl")] == [FEW]
    listed = cli.cmd_replace_sites(run, found, tmp_path / "l.txt", review=review)
    assert listed["findings_left_out"] == {"text-changed-since": 1}
    assert (tmp_path / "l.txt").read_text(encoding="utf-8").split() == [FEW]


def test_a_finding_without_its_review_or_numbered_otherwise_is_refused(tmp_path) -> None:
    run = _start(tmp_path, "wcl-f", [FX.row(MARCH, FX.TEXT_A, raw_data=OLD_RAW)])
    row = finding(MARCH, FX.TEXT_A, {1: ("stale", "x")})
    found = _findings(tmp_path / "f.jsonl", {**row, "round": 2})
    review = _review(tmp_path / "R.jsonl", {MARCH: FX.TEXT_A})
    with pytest.raises(cli.L.LeadsError, match="does not hold round 2"):
        cli.cmd_review_defects(run, found, tmp_path / "d.jsonl", review=review)
    _findings(found, {**row, "findings": [{**row["findings"][0], "n": 2}]})
    with pytest.raises(cli.L.LeadsError, match="numbers its sentences otherwise"):
        cli.cmd_review_defects(run, found, tmp_path / "d.jsonl", review=review)


# ------------------------------------------------------------------------------ lane E and disputes
def test_a_text_the_judge_shortened_is_a_checked_text(chain) -> None:
    """The record of a judged text names the verified text and what the judge took: lane E asks it."""
    outcome = _outcomes(chain["plans"])[MARCH]
    check = outcome["raw_data"][WC4.CHECK_KEY]
    assert check["verified_sha256"] != check["desc_sha256"] and check["judged"]["dropped"] == [4]
    row = FX.row(MARCH, outcome["description"], raw_data=outcome["raw_data"])

    def ask(changed: Mapping[str, Any]) -> tuple[int, dict[str, list[str]]]:
        raw = {**outcome["raw_data"], WC4.CHECK_KEY: changed}
        asked, listed = cli.population(
            [{**row, "raw_data": raw}], excluded=set(), earlier=set(), kind=cli.KIND_ENRICH,
            only={MARCH},
        )  # fmt: skip
        return len(asked), listed

    assert ask(check) == (1, {})
    unjudged = {key: value for key, value in check.items() if key != WC4.JUDGED_KEY}
    assert ask(unjudged) == (0, {"unchecked-text": [MARCH]})
    assert ask({**check, "desc_sha256": "a" * 64}) == (0, {"unchecked-text": [MARCH]})


def _disputed_chunk(root: Path, sentences: Sequence[str]) -> Path:
    """A judged lane-E chunk of one disputed text (its two positions and an open question)."""
    briefs = root / "disputes.jsonl"
    briefs.write_text(json.dumps(EF.dispute_brief(ONE)) + "\n", encoding="utf-8")
    pair = EF.dispute_pair(ONE, EF.sentence("open_question", EF.HOOK, EF.Q_HOOK))
    run = EF.build_enrich_run(root, [EF.p4_row(ONE)], {ONE: pair}, pilot=False, disputes=briefs)[0]
    handoff = root / "handoff" / "j"
    cli.cmd_judge_export(run, handoff, batch_size=5, sample=1, seed=1)
    answer = json.dumps({
        "site_id": ONE,
        "kept": [{"k": k, "verdict": v, "quotes": [], "note": "judged"}
                 for k, v in enumerate(sentences, start=1)],
        "dropped": [], "coherent": True, "note": "judged",
    })  # fmt: skip
    OX.record(run, handoff, {ONE: answer}, cli.ROLE_JUDGE)
    result = cli.cmd_judge_import(run, handoff, client=EF.pages_client(), pace=0.0)
    assert result["passed"] is False
    return run


def test_a_judge_who_takes_one_position_takes_the_whole_dispute_text(tmp_path) -> None:
    run = _disputed_chunk(tmp_path, ["SUPPORTED", "UNSUPPORTED", "SUPPORTED"])
    outcome = _outcomes([run / cli.PLAN_FILE])[ONE]
    cli.cmd_judge_drops(run, apply=True)
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    assert built["not_planned"] == {cli.DISPUTE_ONE_POSITION: [ONE]}
    assert _outcomes([run / cli.PLAN_FILE]) == {}
    # the acceptance asks it of the evidence itself, the writer too (the next test)
    assert WC4.dispute_problems(outcome["evidence"]) == []
    evidence = json.loads(json.dumps(outcome["evidence"]))
    evidence["sentences"][1].update(verdict="DROP", reason="judge-unsupported")
    assert WC4.dispute_problems(evidence)


def test_the_writer_refuses_a_dispute_text_with_one_position(tmp_path, monkeypatch) -> None:
    """A plan the build's own guard did not stop: the last check in front of production is the writer."""
    run = _disputed_chunk(tmp_path, ["SUPPORTED", "UNSUPPORTED", "SUPPORTED"])
    cli.cmd_judge_drops(run, apply=True)
    with monkeypatch.context() as unguarded:
        unguarded.setattr(cli, "_not_planned", lambda *_: None)
        unguarded.setattr(WC4, "dispute_problems", lambda _: [])
        cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
        batches, outcomes = W4.load_wc_plan([run / cli.PLAN_FILE])
        row = EF.p4_row(ONE)
        live = {ONE: {"description": row["description"], "raw_data": row["raw_data"]}}
        rows = W4.plan_wc(batches[0], outcomes=outcomes, live=live).rows
    with pytest.raises(W4.W.WriteRefused, match="without \\['dispute_b'\\]: it names both"):
        W4.validate_rows(W4.Group.WC, rows)
    with pytest.raises(W4.W.WriteRefused, match="without \\['dispute_b'\\]: it names both"):
        W4.plan_wc(batches[0], outcomes=outcomes, live=live)


def test_a_judge_who_takes_the_open_question_leaves_the_two_positions(
    tmp_path,
    capsys,
    monkeypatch,
    api_history,  # noqa: F811
) -> None:
    run = _disputed_chunk(tmp_path, ["SUPPORTED", "SUPPORTED", "INVENTED"])
    cli.cmd_judge_drops(run, apply=True)
    built = cli.cmd_build(run, first_batch=WC4.FIRST_BATCH)
    assert built["not_planned"] == {} and built["o23"]["sentences_dropped"] == {
        "judge-unsupported": 1
    }
    outcome = _outcomes([run / cli.PLAN_FILE])[ONE]
    text = WC4.strip_markers(outcome["description"])
    assert EF.POSITION_A in text and EF.POSITION_B in text
    assert EF.HOOK not in outcome["description"]
    record = outcome["raw_data"][WC4.ENRICH_KEY]
    assert record[WC4.JUDGED_KEY] == {"decision": WC4.O23_DECISION, "dropped": [3]}
    assert record["verified_sha256"] != record["desc_sha256"]
    # the pilot of the lane stands in front of it, and the writer, the gate and the acceptance take it
    first = EF.p4_row(TWO)
    pilot = EF.build_enrich_run(tmp_path / "p", [first], {TWO: EF.good(TWO)}, name="e-pilot",
                                first_batch=WC4.FIRST_BATCH + 7)[1]  # fmt: skip
    monkeypatch.setattr(cli, "wn_pilot_minimum", lambda drawn: 1)
    monkeypatch.setattr(WNW.G, "LANE_N_REPO", Path(api_history["repo"]))
    db = _db([first, EF.p4_row(ONE)])
    argv = ["--group", "WC", "--wc-plan", str(pilot), "--wc-plan", str(run / cli.PLAN_FILE),
            "--apply-root", str(tmp_path / "apply")]  # fmt: skip
    argv += ["--apply", "--step", "100"]
    assert WNW.G.main(argv, runner=db, api_commit=lambda host: api_history["after"]) == 0
    assert "refused by rule: {}" in capsys.readouterr().out
    assert db.sites[ONE].description == outcome["description"]
    accepted = WNW._accept_output(
        tmp_path, capsys, monkeypatch,
        WNW._production(db, tmp_path / "apply" / WNW.G.LANE_PLAN_FILE),
    )  # fmt: skip
    assert "RESULT: 0 deviation(s)" in accepted


# ------------------------------------------------------------------------------ the command line
def test_the_command_line_takes_a_replacement_from_the_findings_to_the_question(
    chain, tmp_path, capsys, monkeypatch
) -> None:
    run = _start(tmp_path, "wn-cli", chain["rows"])
    out = tmp_path / "sites.txt"
    argv = ["replace-sites", "--run-dir", str(run), "--findings", str(chain["found"]), "--thin",
            "--review", str(chain["review"]), "--out", str(out)]  # fmt: skip
    assert cli.main(argv) == 0
    argv = ["export", "--run-dir", str(run), "--handoff", str(tmp_path / "h"), "--wn", "--sites",
            str(out), "--replace", f"{out}{cli.REASONS_SUFFIX}"]  # fmt: skip
    assert cli.main(argv) == 0
    capsys.readouterr()
    assert json.loads((run / cli.POPULATION_FILE).read_text(encoding="utf-8"))["asked"] == 4
    defects = tmp_path / "d.jsonl"
    argv = ["review-defects", "--run-dir", str(run), "--findings", str(chain["found"]), "--out",
            str(defects), "--only", str(out), "--review", str(chain["review"])]  # fmt: skip
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out.rsplit("WC_EXIT", 1)[0])["lines"] == 3


def test_the_old_templates_are_untouched() -> None:
    """The new texts are derived; the ones the finished runs were asked with stay what they were."""
    for old, new in ((P.VERIFY_BRIEF, PP.VERIFY_BRIEF), (P.JUDGE_QUESTION, PP.JUDGE_QUESTION)):
        assert "pinned" not in old and "pinned" in new
    assert E.is_thin(WX.P4_TEXT)
