"""The findings of the offline site review about a description, as lane WC's runs read them.

`site_review/run.py findings --aspect description --out F` writes one row per site: `site_id`, `aspect`,
`status`, `coherent`, `detail` and, under `findings`, the bad sentences (`n`, `why`, `quote`, `detail`,
`text`: the sentence's words) or, when only the whole does not read, the aspect itself. Two commands of
`cli.py` take them against a fresh read:

* `review-defects` writes them as `DESCRIPTION_DEFECTS` lines (`cli.DEFECT_KEYS`), so `defect-sites` and
  `export --sites --defects` carry them into a site-list run like a card run's (`defect_lines`);
* `replace-sites` writes the list and the reasons of a replacement run (decision O34, `reasons`).

A finding holds only for the text the review read. The findings do not say which text that was, the
review's own file does (`REVIEW.jsonl`: `description_sha256` per site and round), so the live text must
have that hash, or the site is left out and counted (`split`). A finding that the whole text does not
read as one names no sentence: nothing else would tell that the text was replaced since.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from phase3.run import read_jsonl
from phase4 import wc4

from wc import leads as L

ASPECT = "description"
STAGE = "site-review"
ROLE = "site_reviewer"
#: The review's reasons that a found quote proves (`site_review/questions.py`: they carry one).
PROVEN = frozenset({"contradicted", "other_place", "stale", "hedge_lost"})
_ROW_KEYS = ("site_id", "aspect", "status", "round", "findings")


def reviewed_texts(path: Path) -> dict[tuple[str, int], str | None]:
    """`(site id, round)` -> the sha256 of the description that round read, of a `REVIEW.jsonl`."""
    return {(row["site_id"], row["round"]): row["description_sha256"] for row in read_jsonl(path)}


def split(
    path: Path, live: Mapping[str, tuple[str, Sequence[str]]], *, review: Path
) -> tuple[dict[str, dict[str, Any]], Counter[str]]:
    """Per site of `live` (site id -> the live text's sha256 and sentences) its description row, and
    how many rows were left out and why. `review` is the `REVIEW.jsonl` the findings came from."""
    read = reviewed_texts(review)
    out: dict[str, dict[str, Any]] = {}
    skipped: Counter[str] = Counter()
    for number, row in enumerate(read_jsonl(path), start=1):
        where = f"{path}:{number}"
        missing = [key for key in _ROW_KEYS if key not in row]
        if missing:
            raise L.LeadsError(f"{where}: a finding without {missing}")
        site_id = row["site_id"]
        if row["aspect"] != ASPECT:
            skipped["another-aspect"] += 1
            continue
        if site_id in out:
            raise L.LeadsError(f"{where}: {site_id} has two description rows")
        if (site_id, row["round"]) not in read:
            raise L.LeadsError(f"{where}: {review} does not hold round {row['round']} of {site_id}")
        if site_id not in live:
            skipped["no-text-to-check"] += 1
            continue
        sha256, sentences = live[site_id]
        if read[site_id, row["round"]] != sha256:
            skipped["text-changed-since"] += 1
        elif not _same_sentences(row, sentences):
            raise L.LeadsError(f"{where}: the review of {site_id} numbers its sentences otherwise")
        else:
            out[site_id] = dict(row)
    return out, skipped


def _same_sentences(row: Mapping[str, Any], live: Sequence[str]) -> bool:
    return all(
        1 <= part["n"] <= len(live) and part["text"].strip() == live[part["n"] - 1].strip()
        for part in row["findings"]
        if "n" in part
    )


def flawed(row: Mapping[str, Any]) -> list[int]:
    """The numbers of the sentences with a finding."""
    return sorted({part["n"] for part in row["findings"] if "n" in part})


def not_standing(row: Mapping[str, Any], of: int) -> list[int]:
    """The sentences a new text need not match: those with a finding, and every one of the `of` when
    the text as a whole does not read as one."""
    return list(range(1, of + 1)) if row.get("coherent") is False else flawed(row)


def reason(row: Mapping[str, Any], of: int) -> str:
    """Why the text is replaced, in one line."""
    numbers = flawed(row)
    said = sorted({str(part["why"]) for part in row["findings"] if part.get("why")})
    parts = []
    if numbers:
        parts.append(f"a review noted {len(numbers)} of its {of} sentences ({', '.join(said)})")
    if row.get("coherent") is False:
        parts.append(f"the text does not read as one ({row['detail']})")
    return "; ".join(parts)


def defect_lines(
    row: Mapping[str, Any], *, name: str, marking: str, desc_sha256: str
) -> list[dict[str, Any]]:
    """The row as `DESCRIPTION_DEFECTS` lines: one per bad sentence, and one tied to no sentence when
    the text as a whole does not read."""
    common = {
        "run": f"site-review-r{row['round']}",
        "site_id": row["site_id"],
        "name": name,
        "basis": marking,
        "owner_lane": "WA" if marking == wc4.Marking.PHASE4.value else "WC",
        "desc_sha256": desc_sha256,
        "stage": STAGE,
        "url": "",
        "verifier": ROLE,
        "mapped_by": ROLE,
    }
    lines = [
        {
            **common,
            "sentence": part["n"],
            "sentence_text": part["text"],
            "candidates": [f"S{part['n']}"],
            "claim": f"{part['why']}: {part.get('detail') or 'no detail'}",
            "quote": part.get("quote") or "",
            "quote_outcome": "found" if part.get("quote") else "none",
            "proven": bool(part.get("quote")) and part["why"] in PROVEN,
        }
        for part in row["findings"]
        if "n" in part
    ]
    if row.get("coherent") is False:
        lines.append(
            {
                **common,
                "sentence": None,
                "sentence_text": None,
                "candidates": [],
                "claim": f"the text does not read as one: {row['detail']}",
                "quote": "",
                "quote_outcome": "none",
                "proven": False,
            }
        )
    return lines
