"""Shared fixtures for lane WN's second contract (decision O32): a page server with two independent
witnesses, answers in the second contract's shapes, and the steps of a run by its commands.

Not a test module (no `test_` prefix). Nothing here opens a socket, calls a model or touches a
database. The answers carry what a recorded answer of today carries: a role and `claude-opus-5-6`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.remediation import wc_fixtures as FX
from tests.remediation import wn_fixtures as WX
from tests.remediation.wc_fixtures import OH

MODEL = "anthropic/claude-opus-5-6 (Claude Code agent)"
AT = "2026-12-22T09:00:00+00:00"
REGISTER = "https://www.example.edu/malta/dates"
PAGES = {
    **FX.PAGES,
    REGISTER: (
        "<html><body><h1>Tarxien Temples</h1><p>Radiocarbon work puts the building of the "
        "Tarxien monuments near 3150 BC. "
        "Finds from the excavation are now shown in a museum in Valletta. An older report "
        "proposed a date of about 2800 BC for the same walls.</p></body></html>"
    ),
}

CALLED = "Tarxien Temples"
S1 = "The Tarxien Temples form an archaeological complex in the town of Tarxien on Malta."
S2 = "Archaeologists date the monuments to approximately 3150 BC."
S3 = "Themistocles Zammit led the excavations of the complex in 1915."
S4 = "Objects from the dig are on display in Valletta."
S2_BOTH = "Dates given for the temple walls range from about 3150 BC to about 2800 BC."
Q_SITE = FX.Q_COMPLEX
Q_DATE = FX.Q_DATE
Q_DATE_2 = FX.quote(REGISTER, "puts the building of the Tarxien monuments near 3150 BC")
Q_OLDER = FX.quote(REGISTER, "proposed a date of about 2800 BC for the same walls")
Q_ZAMMIT = FX.Q_ZAMMIT
Q_ZAMMIT_2 = FX.Q_ZAMMIT_WIKI
Q_FINDS = FX.quote(REGISTER, "Finds from the excavation are now shown in a museum in Valletta.")
Q_NOWHERE = FX.quote(REGISTER, "Bronze tools were found below the paving of the western apse.")


def sentence(text: str, *quotes: dict, by: str | None = None) -> dict[str, Any]:
    return {"text": text, "quotes": list(quotes), "attributed_to": by, "note": "each quote read"}


def draft(site_id: str, *sentences: dict, name: str | None = CALLED) -> str:
    return json.dumps(
        {"site_id": site_id, "name": name, "sentences": list(sentences), "note": "searched"}
    )


def four() -> list[dict[str, Any]]:
    """The whole text: every figure on two witnesses."""
    return [
        sentence(S1, Q_SITE),
        sentence(S2, Q_DATE, Q_DATE_2),
        sentence(S3, Q_ZAMMIT, Q_ZAMMIT_2),
        sentence(S4, Q_FINDS),
    ]


def nothing(site_id: str) -> str:
    return draft(site_id, name=None)


def change(n: int, action: str, text: str | None = None, *quotes: dict, by: str | None = None):
    return {"n": n, "action": action, "text": text, "quotes": list(quotes), "attributed_to": by,
            "note": "the objection holds"}  # fmt: skip


def repair(site_id: str, *changes: dict, name: str = CALLED) -> str:
    return json.dumps(
        {"site_id": site_id, "withdraw": False, "name": name, "changes": list(changes), "note": "n"}
    )


def withdraw(site_id: str) -> str:
    return json.dumps(
        {"site_id": site_id, "withdraw": True, "name": None, "changes": [], "note": "no source"}
    )


def verdicts(
    site_id: str,
    kept: int,
    objections: Mapping[int, tuple[str, str | None]] | None = None,
    *,
    coherent: bool = True,
    broken: Sequence[int] = (),
) -> str:
    """A verifier's answer: `objections` maps a K number to its verdict and proposed wording."""
    objections = objections or {}
    wrong = {"url": REGISTER, "quote": Q_OLDER["quote"]}
    return json.dumps({
        "site_id": site_id,
        "kept": [{"k": k, "verdict": objections.get(k, ("SUPPORTED", None))[0],
                  "quotes": [wrong] if objections.get(k, ("",))[0] == "WRONG" else [],
                  "proposed": objections.get(k, ("", None))[1], "note": "read"}
                 for k in range(1, kept + 1)],
        "coherent": coherent, "broken": list(broken), "note": "read",
    })  # fmt: skip


def judged(
    site_id: str,
    kept: int,
    objections: Mapping[int, str] | None = None,
    *,
    dropped: int = 0,
    coherent: bool = True,
    without: bool | None = None,
) -> str:
    objections = objections or {}
    wrong = {"url": REGISTER, "quote": Q_OLDER["quote"]}
    return json.dumps({
        "site_id": site_id,
        "kept": [{"k": k, "verdict": objections.get(k, "SUPPORTED"),
                  "quotes": [wrong] if objections.get(k) == "WRONG" else [], "note": "judged"}
                 for k in range(1, kept + 1)],
        "dropped": [{"d": d, "verdict": "DROP_OK", "quotes": [], "note": "judged"}
                    for d in range(1, dropped + 1)],
        "coherent": coherent, "coherent_without": coherent if without is None else without,
        "note": "judged",
    })  # fmt: skip


# ------------------------------------------------------------------------------ the steps of a run
def record(run: Path, handoff: Path, answers: Mapping[str, str], role: str) -> None:
    """Each answer where its question lies, under the agent name the brief gives."""
    from wc import cli

    for line in OH.manifest(handoff):
        OH.write_answer(
            handoff,
            model=MODEL,
            batch_id=line["batch_id"],
            stage=line["stage"],
            label=line["label"],
            text=answers[line["label"]],
            answered_by=f"{role}:{cli._run_agent(run, role, line['batch_id'])}",
            now=lambda: AT,
        )


def write(root: Path, name: str, answers: Mapping[str, str], **extra: Any) -> Path:
    """Read, export and import a first-draft run of the sites `answers` names."""
    from wc import cli

    run, handoff = root / "runs" / name, root / "handoff" / f"{name}-w"
    run.mkdir(parents=True)
    cli.cmd_read(run, runner=FX.ReadRunner([WX.wn_row(site) for site in answers]))
    cli.cmd_export(
        run, handoff, batch_size=5, exclude=None, after=[], pilot=None, seed=None, wn=True, **extra
    )
    record(run, handoff, answers, cli.check_role(run))
    cli.cmd_import(run, handoff, client=FX.FakeClient(PAGES), pace=0.0)
    return run


def verify(root: Path, run: Path, answer: Callable[[str, int], str]) -> dict[str, Any]:
    from wc import cli

    handoff = root / "handoff" / f"{run.name}-v"
    cli.cmd_verify_export(run, handoff, batch_size=5)
    shown = cli._verify_round_of(run, handoff)["shown"]
    record(run, handoff, {s: answer(s, len(k)) for s, k in shown.items()}, cli.verify_role(run))
    return cli.cmd_verify_import(run, handoff, client=FX.FakeClient(PAGES), pace=0.0)


def judge(root: Path, run: Path, answer: Callable[[str, int, int], str]) -> dict[str, Any]:
    from wc import cli

    handoff = root / "handoff" / f"{run.name}-j"
    cli.cmd_judge_export(run, handoff, batch_size=5)
    finals = cli._finals(run)
    answers = {
        line["label"]: answer(line["label"], *cli._judge_counts(finals[line["label"]]))
        for line in OH.manifest(handoff)
    }
    record(run, handoff, answers, cli.ROLE_JUDGE)
    return cli.cmd_judge_import(run, handoff, client=FX.FakeClient(PAGES), pace=0.0)


def revise(
    root: Path, name: str, sources: Sequence[Path], after: str, answers: Mapping[str, str]
) -> Path:
    from wc import cli

    run, handoff = root / "runs" / name, root / "handoff" / f"{name}-r"
    cli.cmd_revise_export(run, handoff, sources=sources, after=after, batch_size=5)
    record(run, handoff, answers, cli.check_role(run))
    cli.cmd_import(run, handoff, client=FX.FakeClient(PAGES), pace=0.0)
    return run
