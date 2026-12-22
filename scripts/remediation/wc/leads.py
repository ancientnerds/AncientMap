"""What the database already had about a site, as leads for the writer of its new text (decision O32).

`wc/cli.py leads` makes the file `export --wn --leads FILE` takes: one row per site,
`{site_id, old, findings}`.

* `old`: the sentences of the site's last checked text with the quotes that were on record, read from
  the runs' `FINAL.jsonl` (`last_texts`). A site with a description takes the row whose text is the
  live one; a site without takes the last row that held any sentence (a March text a check cleared, a
  rejected pilot draft). Each sentence says whether that check kept it, and why not.
* `findings`: the rows of the offline site review about the site, as `site_review/run.py findings --out`
  writes them: `site_id`, `aspect`, `status` and, under `findings`, the parts that carry one.

None of it is evidence: the question says so, and the import takes quotes only from pages it fetched.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from phase3.run import read_jsonl
from phase4 import model4 as M
from phase4 import wc4

from wc import prompts_o32 as O32

LEAD_KEYS = frozenset({"site_id", "old", "findings"})
#: Statuses of the site review that note nothing (`site_review`: every aspect is answered).
CLEAN = frozenset({"ok", "none", "in"})
#: A finding's fields that are not the writer's business.
_SKIPPED = frozenset({"site_id", "name", "round", "at", "aspect", "status", "findings"})


class LeadsError(ValueError):
    """A leads file or one of its sources is not what the lane reads."""


def _asked_at(row: Mapping[str, Any]) -> str:
    return max((a["answered_at"] for a in row["evidence"]["answers"]), default="")


def last_texts(finals: Iterable[Path], live: Mapping[str, str | None]) -> dict[str, dict[str, Any]]:
    """Per site of `live` (site id -> its description, `None` for none) the last text on record."""
    best: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in finals:
        for row in read_jsonl(path):
            site_id = row["site_id"]
            if site_id not in live or not row["evidence"]["sentences"]:
                continue
            text = live[site_id]
            if not wc4.is_empty(text) and (
                row["description"] is None
                or M.text_sha256(row["description"]) != M.text_sha256(str(text))
            ):
                continue  # another text than the live one
            at = _asked_at(row)
            if site_id not in best or at > best[site_id][0]:
                best[site_id] = (at, row)
    return {site_id: _old_text(row) for site_id, (_, row) in best.items()}


def _old_text(row: Mapping[str, Any]) -> dict[str, Any]:
    evidence = row["evidence"]
    return {
        "run": evidence["run"],
        "sentences": [
            {
                "text": s["sentence"],
                "kept": s["reason"] is None,
                "reason": s["reason"],
                "note": s["note"],
                "quotes": [
                    {"url": q["url"], "quote": q["quote"]} for q in s["quotes"] if q["verified"]
                ],
            }
            for s in evidence["sentences"]
        ],
    }


def findings_of(path: Path, wanted: set[str]) -> dict[str, list[dict[str, Any]]]:
    """The review's findings per wanted site, `ok` ones left out."""
    out: dict[str, list[dict[str, Any]]] = {}
    for number, row in enumerate(read_jsonl(path), start=1):
        missing = [key for key in ("site_id", "aspect", "status") if not row.get(key)]
        if missing:
            raise LeadsError(f"{path}:{number}: a finding without {missing}")
        if row["site_id"] in wanted and row["status"] not in CLEAN:
            out.setdefault(row["site_id"], []).append(
                {key: value for key, value in row.items() if key != "site_id"}
            )
    return out


def read_leads(path: Path, asked: set[str]) -> dict[str, dict[str, Any]]:
    """The leads of the asked sites, by site; a row of another site is left out (one file serves
    every chunk)."""
    out: dict[str, dict[str, Any]] = {}
    for number, row in enumerate(read_jsonl(path), start=1):
        if set(row) != LEAD_KEYS:
            raise LeadsError(f"{path}:{number}: carries {sorted(row)}, not {sorted(LEAD_KEYS)}")
        if row["site_id"] in out:
            raise LeadsError(f"{path}:{number}: {row['site_id']} has two rows")
        if row["site_id"] in asked and (row["old"] or row["findings"]):
            out[row["site_id"]] = {"old": row["old"], "findings": row["findings"]}
    return out


def _told(part: Mapping[str, Any], skipped: frozenset[str] = frozenset()) -> str:
    return "; ".join(
        f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
        for key, value in part.items()
        if key not in skipped and value not in (None, "", [], {})
    )


def _finding_lines(finding: Mapping[str, Any]) -> str:
    told = _told(finding, _SKIPPED)
    head = f"- {finding['aspect']} is {finding['status']}" + (f" ({told})" if told else "") + "\n"
    return head + "".join(f"    {_told(part)}\n" for part in finding.get("findings", ()))


def leads_block(leads: Mapping[str, Any] | None) -> str:
    """The question's LEADS part, empty without any."""
    if not leads:
        return ""
    out = O32.LEADS_HEAD
    old = leads["old"]
    if old:
        out += O32.LEADS_OLD
        for n, sentence in enumerate(old["sentences"], start=1):
            state = (
                "" if sentence["kept"] else f" [an earlier check removed it: {sentence['reason']}]"
            )
            out += f"L{n}{state}: {sentence['text']}\n"
            if sentence["note"]:
                out += f"    the check's note: {sentence['note']}\n"
            out += _quote_lines(sentence["quotes"])
    if leads["findings"]:
        out += O32.LEADS_FINDINGS + "".join(_finding_lines(f) for f in leads["findings"])
    return out


def stored_text(sentences: Sequence[str]) -> dict[str, Any]:
    """The live text as a lead when no run has it on record: its sentences alone."""
    return {
        "run": None,
        "sentences": [
            {"text": text, "kept": True, "reason": None, "note": None, "quotes": []}
            for text in sentences
        ],
    }


def replaces_block(replaced: Mapping[str, Any] | None) -> str:
    """What a writer is told whose text replaces a stored one (`wc4.replaced_record`), else empty."""
    if replaced is None:
        return ""
    sound = wc4.sound_sentences(replaced)
    return O32.REPLACES.format(
        reason=replaced["reason"],
        bar=max(wc4.MIN_PUBLISHED, sound),
        least=wc4.MIN_PUBLISHED,
        sound=sound,
    )


def _quote_lines(quotes: Sequence[Mapping[str, str]]) -> str:
    return "".join(f'    quote on record: "{q["quote"]}" - {q["url"]}\n' for q in quotes)
