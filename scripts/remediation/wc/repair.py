"""The repair round of lane WN's second contract (decision O32): objections in, a repaired text out.

A repair is a **run of its own** (`wc/cli.py revise-export --from R --after verify|judge`): its round 1
asks, for each site whose text drew an objection in the source run, to settle the objections
(`prompts_o32.REVISE_QUESTION`, `answers_o32.parse_revise`), and everything after it - import, verify,
build, judge, judge-drops - is the commands of any lane-WN run over the repaired text. So nothing a
source run recorded is ever changed, one repair run can take the sites of several source runs, and the
gate reads a repaired text exactly as it reads a first draft.

The chain, per site:

    write -> verify -- every sentence confirmed --> judge -- publishable --> written
                    \\- any doubt --> repair (after verify) -> verify -> judge -- publishable --> written
                                                                     \\- else --> repair (after judge)
                                                                         -> verify -> judge -> written, or out

There is one repair after the verifier and one after the judge. In a repair run a verifier's doubt
drops the sentence. `lineage` carries every earlier answer about the site into the new run's evidence,
so the agents who wrote, verified or judged it before are refused as its verifier or judge, and the AI
disclosure names their models too.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from phase4 import wc4

from wc import answers as A
from wc import prompts_o32 as O32

VERIFY, JUDGE = "verify", "judge"
AFTER = (VERIFY, JUDGE)
STAGE, PREFIX = "revise", "rv"

INCOHERENT = "INCOHERENT"
QUOTE_NOT_FOUND = "QUOTE NOT FOUND"
CONFIRMED_LATER = "CONFIRMED LATER"
_SAID = {
    "WRONG": "a source contradicts or disputes it",
    "UNSUPPORTED": "no source found states it",
    INCOHERENT: "it does not fit the text",
    QUOTE_NOT_FOUND: "code did not find its quote on the page",
    CONFIRMED_LATER: "the judge found support for it after a verifier had doubted it",
}


def _objection(
    n: int | None,
    by: str,
    verdict: str,
    note: str,
    quotes: Sequence[Mapping[str, Any]] = (),
    proposed: str | None = None,
) -> dict[str, Any]:
    return {
        "n": n,
        "by": by,
        "verdict": verdict,
        "note": note,
        "quotes": [dict(quote) for quote in quotes],
        "proposed": proposed,
    }


def _found(quotes: Sequence[Mapping[str, str]], results: Sequence[Any]) -> list[dict[str, Any]]:
    """The objector's quotes with what code said of each (`acceptance.answers.check_quotes`)."""
    return [
        {"url": q["url"], "quote": q["quote"], "found": r["outcome"] == "found"}
        for q, r in zip(quotes, results, strict=True)
    ]


def code_objections(results: Mapping[int, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The sentences the import dropped because a quote was not on its page."""
    return [
        _objection(n, "code", QUOTE_NOT_FOUND, str(result["why"]))
        for n, result in sorted(results.items())
        if not result["counted"]
    ]


def verify_objections(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What a verifier objected to (one row of `VERIFIED.jsonl`, with its `proposed` wordings)."""
    out = []
    for verdict in row["verdicts"]:
        if verdict["verdict"] != wc4.SUPPORTED:
            out.append(
                _objection(
                    verdict["n"],
                    "a verifier",
                    verdict["verdict"],
                    verdict["note"],
                    _found(verdict["quotes"], verdict["quote_results"]),
                    row["proposed"].get(str(verdict["k"])),
                )
            )
    for k in row["broken"]:
        out.append(_objection(row["shown"][k - 1], "a verifier", INCOHERENT, row["note"]))
    return out


def judge_objections(
    row: Mapping[str, Any], kept: Sequence[int], dropped: Sequence[int]
) -> list[dict[str, Any]]:
    """What the judge objected to (one row of `JUDGED.jsonl`; `kept` and `dropped` are the sentence
    numbers of its K and D items), the text as a whole included."""
    out = []
    doubted = False
    for item in row["items"]:
        quotes = _found(item["quotes"], item["quote_results"])
        if item["kind"] == "kept" and item["verdict"] != wc4.SUPPORTED:
            doubted = True
            out.append(
                _objection(
                    kept[item["number"] - 1], "the judge", item["verdict"], item["note"], quotes
                )
            )
        elif item["kind"] == "dropped" and item["verdict"] == "DROP_WRONG" and item["quotes_found"]:
            out.append(
                _objection(
                    dropped[item["number"] - 1], "the judge", CONFIRMED_LATER, item["note"], quotes
                )
            )
    if not (row["coherent_without"] if doubted else row["coherent"]):
        out.append(_objection(None, "the judge", INCOHERENT, row["note"]))
    return out


def record(
    *,
    after: str,
    source: str,
    called: str,
    drafted: Sequence[Mapping[str, Any]],
    objections: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """The `repair` part of a repair run's site: the text as it was drafted and every objection to it,
    in reading order, the objections to the whole text last."""
    ordered = sorted(objections, key=lambda o: (o["n"] is None, o["n"] or 0))
    if not ordered:
        raise ValueError(f"{source}: a repair without an objection")
    return {
        "after": after,
        "source": source,
        "called": called,
        "sentences": [dict(sentence) for sentence in drafted],
        "objections": ordered,
    }


# ------------------------------------------------------------------------------ the question
def sentence_lines(repair: Mapping[str, Any]) -> str:
    lines = []
    for n, sentence in enumerate(repair["sentences"], start=1):
        lines.append(f"S{n}: {sentence['text']}")
        lines.extend(
            f'    quote: "{q["quote"]}" - {q["url"]} (title: {q["title"]})'
            for q in sentence["quotes"]
        )
    return "\n".join(lines)


def objection_lines(repair: Mapping[str, Any]) -> str:
    lines = []
    for objection in repair["objections"]:
        where = "The text as a whole" if objection["n"] is None else f"S{objection['n']}"
        verdict = objection["verdict"]
        lines.append(
            f"{where}: {verdict} ({_SAID[verdict]}), says {objection['by']}: {objection['note']}"
        )
        lines.extend(
            f'    its quote ({"found" if q["found"] else "not found"}): "{q["quote"]}" - {q["url"]}'
            for q in objection["quotes"]
        )
        if objection["proposed"] is not None:
            lines.append(f"    proposed wording: {objection['proposed']}")
    return "\n".join(lines)


def revise_prompt(entry: Mapping[str, Any], *, site: str, limits: Mapping[str, int]) -> str:
    """The exact repair question about one site."""
    repair = entry["repair"]
    return O32.REVISE_QUESTION.format(
        site=site,
        site_id=entry["site_id"],
        after=O32.AFTER[repair["after"]],
        called=repair["called"],
        sentences=sentence_lines(repair),
        objections=objection_lines(repair),
        max_run=A.MAX_SHARED_RUN,
        **limits,
    )
