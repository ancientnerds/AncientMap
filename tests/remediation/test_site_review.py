"""The site review: its question, the machine checks of an answer, the packet and the run directory.

Everything runs on a small world built in `tmp_path`: a snapshot, a wiki cache, a harvest, one lane WC
run and a picture store. Nothing here reads production, the network or a real run."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_REMEDIATION = Path(__file__).resolve().parents[2] / "scripts" / "remediation"
if str(_REMEDIATION) not in sys.path:
    sys.path.insert(0, str(_REMEDIATION))

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from gallery_audit.vision import Images  # noqa: E402
from identity import common  # noqa: E402
from identity.wiki import WikiIndex  # noqa: E402
from site_review import packet as P  # noqa: E402
from site_review import questions as QU  # noqa: E402
from site_review import run as R  # noqa: E402

A = "aaaaaaaa-0000-4000-8000-000000000001"  # lane L, checked, with card and picture
B = "bbbbbbbb-0000-4000-8000-000000000002"  # nothing but a name and a point
C = "cccccccc-0000-4000-8000-000000000003"  # lane W
MODEL = "claude-opus-5-6"

TEXT_A = (
    "Alpha Fort is a hillfort in Wales. It was built around 500 BC. The site has three stone banks."
)
CARD_A = "Three stone banks ring the hill. It is the oldest fort in Wales, built 500 BC."
TEXT_C = "Gamma is an ancient city in Lycia. It had a theatre."
ARTICLE_A = (
    "Alpha Fort is a hillfort in Wales, perhaps built around 500 BC.\n"
    "== Archaeology ==\nTwo earthen banks ring the hill. "
    + "The ditch was cut in the rock. " * 600
    + "\nA hoard of forty coins was found in the last trench.\n== References ==\nBook of forts."
)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def site(sid: str, name: str, **fields: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "site_id": sid,
        "name": name,
        "country": "Wales",
        "site_type": "Fortress/citadel",
        "period_start": -500,
        "period_end": None,
        "period_name": "500 BC - 1 AD",
        "lat": 52.0,
        "lon": -3.0,
        "source_url": "https://en.wikipedia.org/wiki/Alpha_Fort",
        "description": None,
        "scope_status": None,
        "parent_site_id": None,
        "thumbnail_url": None,
        "citations": None,
        "description_provenance": None,
        "description_check": None,
        "card_provenance": None,
        "card": None,
        "aliases": [name],
        "qids": [],
        "enwiki": [],
        "picture": None,
    }
    return {**row, **fields}


def picture(name: str, size: int | None) -> dict[str, Any]:
    return {
        "id": 7,
        "filename": name,
        "title": "Alpha Fort from the south",
        "author": "A. Person",
        "license": "CC BY-SA 4.0",
        "commons_page_url": None,
        "width": 40,
        "height": 30,
        "is_hero": True,
        "source_type": "commons",
        "file_size_bytes": size,
    }


def exported() -> dict[str, list[dict[str, Any]]]:
    """What the production read returns, before `snapshot_rows`."""
    return {
        "site": [
            site(
                A,
                "Alpha Fort",
                description=TEXT_A,
                card=CARD_A,
                qids=["Q1"],
                aliases=["Alpha Fort", "Caer Alpha"],
                description_provenance={"lane": "L"},
                description_check={
                    "run": "wc-test",
                    "desc_sha256": hashlib.sha256(TEXT_A.encode()).hexdigest(),
                },
                picture=picture("alpha.jpg", None),
            ),
            site(
                B,
                "Beta",
                site_type=None,
                period_start=None,
                period_name="Undated",
                source_url=None,
                lat=52.001,
            ),
            site(
                C,
                "Gamma",
                country="Türkiye",
                description=TEXT_C,
                qids=["Q1"],
                lat=36.4,
                lon=30.5,
                source_url="https://en.wikipedia.org/wiki/Gamma",
                description_provenance={
                    "lane": "W",
                    "sources": [{"url": "https://en.wikipedia.org/wiki/Gamma?oldid=5"}],
                },
                picture=None,
                thumbnail_url="https://upload.wikimedia.org/x/Gamma_theatre.jpg",
            ),
        ],
        "near": [
            {"site_id": A, "id": B, "name": "Beta", "site_type": None, "metres": 111},
            {"site_id": B, "id": A, "name": "Alpha Fort", "site_type": "Fortress/citadel", "metres": 111},
        ],
        "field": [
            {
                "site_id": A,
                "column_name": "period_start",
                "run_stamp": "wd5-1",
                "new_value": "-500",
                "evidence": [
                    {"url": "https://coflein.example/alpha", "quote": "the fort dates to 500 BC"},
                    {"url": "docs/rule.md", "quote": "a rule"},
                ],
            },
            {
                "site_id": A,
                "column_name": "site_type",
                "run_stamp": "wd5-1",
                "new_value": "Temple",
                "evidence": [{"url": "https://x.example", "quote": "an earlier value"}],
            },
            {
                "site_id": C,
                "column_name": "period_start",
                "run_stamp": "edge",
                "new_value": "-500.0",
                "evidence": [{"status": "RULE"}],
            },
        ],
    }  # fmt: skip


def write_snapshot(run: Path, number: int, rows: list[dict[str, Any]]) -> None:
    path = run / R.snapshot_name(number)
    common.write_jsonl(path, rows)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    meta = {"read_at": f"2026-12-2{number} 21:00:00+00", "count": len(rows), "sha256": digest}
    write_json(path.with_suffix(".json"), {"snapshot": path.name, **meta})


def reading(monkeypatch: Any, rows: dict[str, list[dict[str, Any]]]) -> None:
    """Production answers the next `snapshot` with `rows`."""
    lines = [{"kind": kind, "row": row} for kind, part in rows.items() for row in part]
    lines.append({"kind": "snapshot", "row": {"exported_at": "2026-12-24 21:00:00+00"}})

    def write(script: str, path: Path) -> None:
        assert script == R.snapshot_script()
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")

    monkeypatch.setattr(R, "write_tagged_export", write)


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Any]:
    from PIL import Image

    wiki = tmp_path / "wiki"
    pages = [
        (A, "Alpha Fort", ARTICLE_A, None),
        (A, "Alpha Hillfort", ARTICLE_A, "Alpha Fort"),
        (C, "Gamma", "Gamma is an ancient city in Lycia. It had a theatre.", None),
    ]
    lines = []
    for number, (sid, title, text, target) in enumerate(pages):
        name = f"en/{number}.json"
        write_json(
            wiki / name,
            {"lang": "en", "title": title, "resolved_title": target or title, "text": text},
        )
        lines.append({"site_id": sid, "lang": "en", "title": title, "file": name})
    write_json(wiki / "en/9.json", {"lang": "en", "title": "Beta Camp", "missing": True})
    lines.append({"site_id": B, "lang": "en", "title": "Beta Camp", "file": "en/9.json"})
    common.write_jsonl(wiki / "INDEX.jsonl", lines)

    harvest = tmp_path / "harvest"
    write_json(harvest / "CLASSES.json", {"Q9": {"label": "hillfort"}})
    write_json(harvest / P.H.ITEM_LABELS_FILE, {})
    value = {"time": "-0500-00-00T00:00:00Z", "precision": 7}
    write_json(
        harvest / "entities" / "Q1.json",
        {
            "labels": {"en": {"value": "Alpha Fort"}},
            "descriptions": {"en": {"value": "hillfort in Wales"}},
            "claims": {
                "P31": [
                    {
                        "rank": "normal",
                        "mainsnak": {"snaktype": "value", "datavalue": {"value": {"id": "Q9"}}},
                    }
                ],
                "P571": [
                    {
                        "rank": "normal",
                        "mainsnak": {"snaktype": "value", "datavalue": {"value": value}},
                    }
                ],
                "P625": [
                    {
                        "rank": "normal",
                        "mainsnak": {
                            "snaktype": "value",
                            "datavalue": {"value": {"latitude": 52.02, "longitude": -3.0}},
                        },
                    }
                ],
            },
        },
    )
    runs = tmp_path / "runs"
    (runs / "wc-test").mkdir(parents=True)
    found = {"url": "https://coflein.example/alpha", "outcome": "found"}
    common.write_jsonl(
        runs / "wc-test" / "FINAL.jsonl",
        [
            {
                "site_id": A,
                # the check numbered another text: its sentence 1 was dropped, so 2 and 3 stand as 1, 2
                "decisions": [
                    {"n": 1, "text": None},
                    {"n": 2, "text": "Alpha Fort is a hillfort in Wales."},
                    {"n": 3, "text": "It was built around 500 BC."},
                ],
                "evidence": {
                    "sentences": [
                        {"n": 1, "quotes": [{**found, "quote": "of the dropped sentence"}]},
                        {"n": 2, "quotes": [{**found, "quote": "a hillfort in mid Wales"}]},
                        {
                            "n": 3,
                            "quotes": [
                                {**found, "quote": "the rampart is of 500 BC"},
                                {**found, "outcome": "missing", "quote": "never found"},
                            ],
                        },
                    ]
                },
            }
        ],
    )
    store = tmp_path / "store"
    (store / "aaaaaaaa").mkdir(parents=True)
    Image.new("RGB", (40, 30), (10, 200, 10)).save(store / "aaaaaaaa" / "alpha.jpg")

    run = tmp_path / "run"
    rows = R.snapshot_rows(exported())
    write_snapshot(run, 1, rows)
    return {
        "run": run,
        "handoff": tmp_path / "handoff",
        "rows": {row["site_id"]: row for row in rows},
        "sources": {
            "wiki": WikiIndex.load(wiki),
            "harvest": P.Harvest(harvest),
            "evidence": P.Evidence(runs),
            "store": Images((store,)),
        },
        "args": ["--wiki-cache", str(wiki), "--harvest", str(harvest), "--runs", str(runs),
                 "--store", str(store)],
    }  # fmt: skip


def render(world: dict[str, Any], sid: str, cell: str | None = None) -> P.Packet:
    sources = {k: v for k, v in world["sources"].items() if k != "store"}
    return P.render(
        world["rows"][sid], number=1, cell=cell, article_dir="X:/run/articles", **sources
    )


# ----------------------------------------------------------------------------------- the question
def test_the_question_text_is_pinned() -> None:
    """A recorded round is bound to its text: a change is a new prompt id, not an edit."""
    text = QU.rules(["Temple", "Tomb"])
    assert QU.PROMPT_ID in text
    assert P.sha(text) == "9e0563ca5a7a2c349f8d0f76d139ae17741288f68399550e30d940bf890e9f48"


def test_the_question_asks_the_projects_own_scope_rule() -> None:
    text = QU.rules(["Temple"])
    for verdict in QU.SJ.RETIRING:
        assert QU.SJ.QUESTIONS[verdict] in text
        assert verdict.lower() in QU.SCOPE_WHY


def test_every_closed_list_is_named_in_the_question() -> None:
    text = QU.rules(["Temple"])
    words = {*QU.ASPECTS, *QU.SENTENCE_WHY, *QU.CLAIM_WHY, *QU.PICTURE_WHY, *QU.IDENTITY_PART}
    assert [word for word in sorted(words) if word not in text] == []


def test_proposable_types_are_canonical_held_once_and_no_placeholder() -> None:
    types = QU.proposable_types(["Temple", "Temple", "Archaeological site", "Made up", "Tomb"])
    assert sorted(types) == ["Temple", "Tomb"]
    every = QU.proposable_types(list(QU.CANONICAL_TYPES))
    assert len(every) == len(set(every))


# ------------------------------------------------------------------------------- the machine checks
RECORD = "name: Alpha Fort\ncountry: Wales   type: Fortress/citadel\nperiod: band 500 BC - 1 AD"
SUBJECT = QU.Subject(
    site_id=A,
    name="Alpha Fort",
    site_type="Fortress/citadel",
    country="Wales",
    band="500 BC - 1 AD",
    sentences=(
        "Alpha Fort is a hillfort in Wales.",
        "It was built around 500 BC.",
        "The site has three stone banks.",
    ),
    card=CARD_A,
    empty=frozenset(),
    neighbours=(B,),
    types=("Fortress/citadel", "Temple"),
    borderline=False,
    record=RECORD,
    texts=(
        f"SITE 1\n\n{RECORD}\n\n{TEXT_A}\nCARD: {CARD_A}\nperhaps built around 500 BC. Two earthen banks ring the hill.\n"
        "The Iron Age fort. A Bronze\nAge barrow of 1900 BC stands on it. title: Beta church",
        "A hoard of forty coins was found in the last trench.",
    ),
)


def good() -> dict[str, Any]:
    return {
        "site_id": A,
        "identity": "ok",
        "name": "ok",
        "site_type": "ok",
        "period": "ok",
        "location": "ok",
        "source_url": "ok",
        "description": {"coherent": True, "sentences": [1, 2, 3]},
        "card": {
            "claims": [
                "Three stone banks ring the hill",
                "the oldest fort in Wales",
                "built 500 BC",
            ]
        },
        "picture": "ok",
        "duplicate": "none",
        "scope": "in",
        "needs_web": [],
    }


def answered(**changes: Any) -> dict[str, Any]:
    return {**good(), **changes}


def problems(subject: QU.Subject = SUBJECT, **changes: Any) -> str:
    with pytest.raises(QU.AnswerRefused) as caught:
        QU.check_answer(answered(**changes), subject)
    return "; ".join(caught.value.problems)


def with_empty(*fields: str) -> QU.Subject:
    from dataclasses import replace

    return replace(SUBJECT, empty=frozenset(fields))


def test_a_clean_answer_is_every_aspect_ok() -> None:
    out = QU.check_answer(good(), SUBJECT)
    assert list(out["aspects"]) == list(QU.ASPECTS)
    assert {QU.finding_status(entry) for entry in out["aspects"].values()} == {None}
    assert out["needs_web"] == []


def test_findings_are_read_with_their_parts() -> None:
    out = QU.check_answer(
        answered(
            period={
                "status": "wrong",
                "proposed": -1900,
                "quote": "barrow of 1900 BC",
                "detail": "x",
            },
            description={
                "coherent": True,
                "sentences": [
                    1,
                    {
                        "n": 2,
                        "status": "unclear",
                        "why": "hedge_lost",
                        "quote": "perhaps built around",
                        "detail": "x",
                    },
                    {
                        "n": 3,
                        "status": "wrong",
                        "why": "contradicted",
                        "quote": "Two earthen banks",
                        "detail": "x",
                    },
                ],
            },
            duplicate={
                "status": "same_place",
                "of": B[:8],
                "quote": "title: Beta church",
                "detail": "x",
            },
            scope={
                "status": "out",
                "why": "not_a_site",
                "quote": "title: Beta church",
                "detail": "x",
            },
        ),
        SUBJECT,
    )["aspects"]
    assert out["description"]["status"] == "wrong"
    assert out["description"]["sentences"][2]["text"] == "The site has three stone banks."
    assert out["period"]["proposed_band"] == "3000 - 1500 BC"
    assert out["duplicate"]["of"] == B
    assert [QU.finding_status(out[a]) for a in ("duplicate", "scope")] == ["wrong", "wrong"]


def test_a_quote_may_stand_in_the_full_article_and_run_over_a_line_break() -> None:
    for quote in ("A hoard of forty coins", "A Bronze Age barrow"):
        QU.check_answer(
            answered(location={"status": "wrong", "quote": quote, "detail": "x"}), SUBJECT
        )


FINDING = {"status": "wrong", "quote": "Two earthen banks", "detail": "x"}


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"site_id": B}, "is not"),
        ({"extra": "ok"}, "unknown keys ['extra']"),
        ({"location": "fine"}, "needs a status of"),
        ({"location": {**FINDING, "quote": "Four earthen banks"}}, "not in the packet"),
        ({"location": {**FINDING, "quote": "banks"}}, "at least 8 characters"),
        ({"location": {"status": "wrong", "detail": "x"}}, "needs a quote"),
        ({"location": {**FINDING, "detail": " "}}, "needs a detail"),
        ({"location": {**FINDING, "note": "x"}}, "unknown keys ['note']"),
        ({"location": "missing"}, "the field is filled"),
        ({"identity": FINDING}, "needs a part"),
        ({"name": FINDING}, "the proposed name"),
        ({"site_type": FINDING}, "the proposed type"),
        ({"site_type": {**FINDING, "proposed": "Castle"}}, "not a type of the list"),
        ({"site_type": {**FINDING, "proposed": "Fortress/citadel"}}, "the type the site has"),
        ({"name": {**FINDING, "proposed": "Alpha  Fort"}}, "the name the site has"),
        ({"period": FINDING}, "proposed start year"),
        ({"period": {**FINDING, "proposed": -400}}, "lies in the band the page shows"),
        ({"period": {**FINDING, "proposed": "Bronze Age"}}, "does not name the period"),
        ({"period": {**FINDING, "proposed": "Long Ago"}}, "give the start year instead"),
        ({"period": {**FINDING, "proposed": True}}, "a year (BC negative)"),
        ({"description": "ok"}, "needs sentences"),
        ({"description": {"coherent": True, "sentences": [1, 2]}}, "the text has 1 to 3"),
        ({"description": {"coherent": True, "sentences": [1, 2, 3, 3]}}, "the text has 1 to 3"),
        ({"description": {"coherent": True, "sentences": [1, 2, 3, 4]}}, "not one of the 3"),
        ({"description": {"sentences": [1, 2, 3]}}, "needs coherent"),
        ({"description": {"coherent": False, "sentences": [1, 2, 3]}}, "coherent false needs"),
        (
            {"description": {"coherent": True, "status": "wrong", "sentences": [1, 2, 3]}},
            "its parts make it 'ok'",
        ),
        ({"card": "ok"}, "needs claims"),
        ({"card": {"claims": ["Three stone banks", "four coins"]}}, "is not in the card"),
        ({"card": {"claims": ["Three stone banks ring the hill"]}}, "no claim covers"),
        ({"card": {"claims": ["t"]}}, "in whole words"),
        ({"card": {"claims": ["the"]}}, "no claim covers 'Three stone banks ring'"),
        (
            {"card": {"claims": ["Three stone banks ring the hill", "the oldest fort in Wales"]}},
            "no claim covers ', built 500 BC.'",
        ),
        ({"picture": {**FINDING, "why": "ugly", "seen": "x"}}, "needs a why of"),
        ({"picture": {**FINDING, "why": "other_place"}}, "needs seen"),
        ({"duplicate": {**FINDING, "status": "same_place", "of": C}}, "one listed neighbour"),
        ({"duplicate": {**FINDING, "status": "same_place", "of": "bbbb"}}, "one listed neighbour"),
        ({"scope": {**FINDING, "status": "out"}}, "needs a why of"),
        ({"scope": {**FINDING, "status": "out", "why": "medieval_subject"}}, "not for this entry"),
        ({"needs_web": "none"}, "is a list of at most"),
        ({"needs_web": ["x"] * 7}, "is a list of at most"),
    ],
)
def test_the_machine_refuses(changes: dict[str, Any], expected: str) -> None:
    assert expected in problems(**changes)


@pytest.mark.parametrize("aspect", ["name", "site_type", "period", "location", "source_url"])
def test_a_line_of_the_record_proves_nothing_about_the_record(aspect: str) -> None:
    proposed = {"name": "Beta", "site_type": "Temple", "period": -1900}
    finding = {"status": "wrong", "detail": "x"}
    if aspect in proposed:
        finding["proposed"] = proposed[aspect]
    for quote in ("type: Fortress/citadel", "band 500 BC - 1 AD"):
        assert "is the text it judges" in problems(**{aspect: {**finding, "quote": quote}})
    QU.check_answer(answered(**{aspect: {**finding, "quote": "Two earthen banks"}}), SUBJECT)


def test_a_line_of_the_record_dates_no_undated_site() -> None:
    period = {"status": "missing", "proposed": -400, "quote": "band 500 BC - 1 AD"}
    assert "is the text it judges" in problems(with_empty("period"), period=period)


def test_claims_that_overlap_cover_the_card_together() -> None:
    claims = [
        "Three stone banks",
        "stone banks ring the hill.",
        "oldest fort in Wales, built",
        "built 500 BC",
    ]
    out = QU.check_answer(answered(card={"claims": claims}), SUBJECT)
    assert out["aspects"]["card"]["status"] == "ok"


@pytest.mark.parametrize(
    ("card", "claim", "left"),
    [
        ("It was not a fort.", "a fort", "not"),
        ("Perhaps a tomb.", "a tomb", "Perhaps"),
        ("It stood for 3 or 13 years.", "3", "13 years."),
    ],
)
def test_a_negation_a_hedge_and_a_number_are_never_left_out(
    card: str, claim: str, left: str
) -> None:
    found = "; ".join(QU._uncovered(card, [claim]))
    assert left in found


def test_an_aspect_left_out_is_refused() -> None:
    answer = good()
    del answer["scope"], answer["needs_web"]
    with pytest.raises(QU.AnswerRefused) as caught:
        QU.check_answer(answer, SUBJECT)
    assert caught.value.problems[0] == "scope: is not answered"
    assert caught.value.problems[1].startswith("needs_web")


@pytest.mark.parametrize(
    ("part", "expected"),
    [
        (
            {"status": "unclear", "why": "contradicted", "quote": "Two earthen banks"},
            "always wrong",
        ),
        ({"status": "wrong", "why": "not_in_source", "searched": ["bank"]}, "always unclear"),
        ({"status": "unclear", "why": "not_in_source"}, "needs searched"),
        ({"status": "unclear", "why": "hedge_lost"}, "needs a quote"),
        ({"status": "unclear", "why": "stale"}, "needs a quote"),
        ({"status": "unclear", "why": "dull"}, "needs a why of"),
        (
            {"status": "wrong", "why": "contradicted", "quote": "has three stone banks"},
            "is the text it judges",
        ),
    ],
)
def test_a_sentence_finding_keeps_the_rules_of_its_reason(
    part: dict[str, Any], expected: str
) -> None:
    sentences = [1, 2, {"n": 3, "detail": "x", **part}]
    assert expected in problems(description={"coherent": True, "sentences": sentences})


def test_a_lost_referent_and_an_unsupported_sentence_need_no_quote() -> None:
    sentences = [
        1,
        {"n": 2, "status": "unclear", "why": "referent_lost", "detail": "x"},
        {"n": 3, "status": "unclear", "why": "not_in_source", "searched": ["bank"], "detail": "x"},
    ]
    out = QU.check_answer(answered(description={"coherent": True, "sentences": sentences}), SUBJECT)
    assert out["aspects"]["description"]["status"] == "unclear"


def test_a_text_that_does_not_hold_together_is_unclear() -> None:
    text = {"coherent": False, "sentences": [1, 2, 3], "detail": "It never says what it is."}
    out = QU.check_answer(answered(description=text), SUBJECT)
    assert out["aspects"]["description"]["status"] == "unclear"


def test_an_empty_field_is_missing_and_only_that() -> None:
    subject = with_empty("card", "period")
    assert "the field is empty" in problems(subject)
    out = QU.check_answer(
        answered(
            card="missing",
            period={"status": "missing", "proposed": "Iron Age", "quote": "The Iron Age fort"},
        ),
        subject,
    )["aspects"]
    assert QU.finding_status(out["card"]) == "missing"
    assert out["period"]["proposed_band"]
    assert "not in the packet" in problems(
        subject,
        card="missing",
        period={"status": "missing", "proposed": -300, "quote": "of the third century"},
    )


# ------------------------------------------------------------------------------------- the packet
def test_the_packet_of_a_checked_text_shows_the_quotes_of_each_live_sentence(world: Any) -> None:
    made = render(world, A, cell="cell 1 of r1-b0001-1.jpg")
    assert made.sentences == SUBJECT.sentences
    first, second, third = (made.text.index(f"[{n}] ") for n in (1, 2, 3))
    assert first < made.text.index("a hillfort in mid Wales") < second
    assert second < made.text.index("the rampart is of 500 BC") < third
    assert "(no quote on record)" in made.text[third:]
    assert "of the dropped sentence" not in made.text
    assert "never found" not in made.text


def test_the_packet_carries_the_record_and_what_is_on_disk(world: Any) -> None:
    text = render(world, A, cell="cell 1 of r1-b0001-1.jpg").text
    for line in (
        f"===== SITE 1 | site_id {A} =====",
        "other names: Caer Alpha",
        "period: band 500 BC - 1 AD (start -500)   label: 500 BC - 1 AD",
        'period: "the fort dates to 500 BC" (https://coflein.example/alpha)',
        f"CARD: {CARD_A}",
        "PICTURE: cell 1 of r1-b0001-1.jpg",
        "title: Alpha Fort from the south   author: A. Person   licence: CC BY-SA 4.0",
        "WIKIDATA Q1: Alpha Fort - hillfort in Wales",
        "is a: hillfort; beginning: -500 (century)",
        "item's point 52.0200, -3.0000: 2.2 km from our point",
        "bbbbbbbb Beta (no type), 111 m",
        "cccccccc Gamma (Fortress/citadel), ",
    ):
        assert line in text, line
    assert "a rule" not in text  # a file of ours is no source for a site
    assert "an earlier value" not in text  # the journalled value is not the live one


def test_the_article_is_cut_named_and_kept_whole_beside_the_packet(world: Any) -> None:
    made = render(world, A)
    assert f"Full article: X:/run/articles/{A}-1.txt" in made.text
    assert "forty coins" not in made.text
    assert [name for name, _ in made.articles] == [f"{A}-1.txt"]
    assert "forty coins" in made.articles[0][1] and "Book of forts" in made.articles[0][1]
    assert "SECOND ARTICLE" not in made.text  # 'Alpha Hillfort' redirects to the same article
    assert max(map(len, made.text.split("\n"))) <= P.WRAP_CHARS


def test_the_records_block_is_found_in_the_packet(world: Any) -> None:
    text = P.record_of(render(world, A).text)
    assert text.startswith("name: Alpha Fort\n") and "\nscope: " in text
    assert "WHY THESE VALUES" not in text and "DESCRIPTION" not in text


def test_the_packet_of_an_empty_record_says_so(world: Any) -> None:
    made = render(world, B)
    for line in (
        "country: Wales   type: (empty)",
        "period: (empty)   label: Undated",
        "source_url: (empty)",
        "DESCRIPTION: (empty)",
        "CARD: (empty)",
        "PICTURE: (empty)",
        "WIKIDATA: no item linked",
        "ARTICLE https://en.wikipedia.org/wiki/Beta_Camp: this page does not exist",
    ):
        assert line in made.text, line
    assert made.sentences == ()
    assert P.empty_fields(world["rows"][B]) == {
        "site_type", "period", "source_url", "description", "card", "picture",
    }  # fmt: skip


def test_a_wikipedia_text_is_named_as_taken_and_a_hotlinked_picture_by_its_title(
    world: Any,
) -> None:
    text = render(world, C).text
    assert (
        "DESCRIPTION (taken word for word from https://en.wikipedia.org/wiki/Gamma?oldid=5" in text
    )
    assert "no quote on record" not in text
    assert "PICTURE: not local, judge the title\ntitle: Gamma theatre.jpg" in text
    assert "period: set by a rule from the 2025 import" in text


def test_a_check_record_without_its_run_stops_the_export(world: Any) -> None:
    row = copy.deepcopy(world["rows"][A])
    row["description_check"]["run"] = "gone"
    with pytest.raises(P.PacketError, match="is missing"):
        world["sources"]["evidence"].quotes(row, SUBJECT.sentences)


def test_a_closing_section_goes_and_the_text_after_it_stays() -> None:
    text = "Intro.\n== Références ==\nBook.\n=== Liens ===\nLink.\n== Fouilles ==\nTrench."
    assert P.body(text) == "Intro.\n== Fouilles ==\nTrench."


# ----------------------------------------------------------------------------------- the snapshot
def test_a_site_with_the_same_item_is_a_neighbour_however_far(world: Any) -> None:
    near = world["rows"][A]["neighbours"]
    assert [(n["id"], n.get("same_item")) for n in near] == [(C, True), (B, None)]


def test_a_read_without_a_site_is_refused() -> None:
    with pytest.raises(R.ReviewError, match="no visible site"):
        R.snapshot_rows({"site": [], "near": [], "field": []})


def test_the_snapshot_is_read_only_and_leaves_retired_sites_out() -> None:
    script = R.snapshot_script()
    assert "READ ONLY" in script and "default_transaction_read_only" in script
    assert script.count(R.SHOWN) == 3
    assert not any(word in script.upper() for word in ("INSERT ", "UPDATE ", "DELETE "))


def test_a_changed_snapshot_is_refused(world: Any) -> None:
    with (world["run"] / R.snapshot_name(1)).open("a", encoding="utf-8") as handle:
        handle.write("{}\n")
    with pytest.raises(R.ReviewError, match="is not the read"):
        R.read_snapshot(world["run"])


def test_a_read_is_kept_once_a_round_was_asked_from_it(world: Any, monkeypatch: Any) -> None:
    run = world["run"]
    reading(monkeypatch, exported())
    assert R.snapshot(run)["snapshot"] == "SNAPSHOT-1.jsonl"  # nobody was asked: replaced
    export(world, batch_size=2, batches=1)
    asked_from = (run / "SNAPSHOT-1.jsonl").read_bytes()
    assert R.snapshot(run)["snapshot"] == R.snapshot(run)["snapshot"] == "SNAPSHOT-2.jsonl"
    assert (run / "SNAPSHOT-1.jsonl").read_bytes() == asked_from
    assert R.rounds(run)[0]["snapshot"] == "SNAPSHOT-1.jsonl"
    assert not (run / "EXPORT.jsonl").exists()


def test_a_run_without_a_read_exports_nothing(world: Any) -> None:
    (world["run"] / "SNAPSHOT-1.json").unlink()  # as a read cut off before its last file leaves it
    with pytest.raises(R.ReviewError, match="no finished snapshot"):
        export(world)


# ---------------------------------------------------------------------------------------- the run
def export(world: Any, **options: Any) -> dict[str, Any]:
    return R.export(world["run"], world["handoff"], **world["sources"], **options)


def answers() -> list[dict[str, Any]]:
    a = answered(
        period={"status": "wrong", "proposed": 300, "quote": "hoard of forty coins", "detail": "x"}
    )
    b = {
        **good(), "site_id": B, "site_type": "missing", "period": "missing",
        "source_url": "missing", "description": "missing", "card": "missing", "picture": "missing",
        "needs_web": ["Beta is a Roman camp"],
    }  # fmt: skip
    return [a, b]


def record(world: Any, batch: str, given: Any, model: str = MODEL) -> dict[str, Any]:
    return R.record(
        world["run"], world["handoff"], batch, agent="agent-1", model=model, answers=given,
        clock=lambda: "2026-12-22T10:00:00+00:00",
    )  # fmt: skip


def test_the_export_asks_the_unproven_texts_first_and_keeps_the_order(world: Any) -> None:
    made = export(world, batch_size=2)
    order = R.order_rows(world["run"], 1)
    assert [(r["site_id"], r["batch_id"], r["place"], r["lane"]) for r in order] == [
        (A, "r1-b0001", 1, "L"), (B, "r1-b0001", 2, None), (C, "r1-b0002", 1, "W"),
    ]  # fmt: skip
    assert made["sites"] == 3 and made["pictures"] == 1 and made["not_local"] == 1
    for row in order:
        assert (
            world["handoff"] / OH.prompt_relpath(row["batch_id"], QU.STAGE, row["site_id"])
        ).exists()
    part = (world["run"] / "packets/r1-b0001/PART-1.txt").read_text(encoding="utf-8")
    assert part.index("SITE 1") < part.index("SITE 2")


def test_a_handoff_is_one_round(world: Any) -> None:
    export(world)
    with pytest.raises(R.ReviewError, match="exported once"):
        export(world)
    world["handoff"] = world["handoff"].with_name("handoff-2")
    with pytest.raises(R.ReviewError, match="asked from SNAPSHOT-1.jsonl already"):
        export(world, sites=[C])  # the same old text a second time
    write_snapshot(world["run"], 2, list(world["rows"].values()))
    assert export(world, sites=[C])["round"] == 2
    assert [row["batch_id"] for row in R.order_rows(world["run"], 2)] == ["r2-b0001"]


def test_two_rounds_may_share_a_read_when_they_ask_different_sites(world: Any) -> None:
    export(world, sites=[A])
    world["handoff"] = world["handoff"].with_name("handoff-2")
    assert export(world, sites=[B, C])["sites"] == 2


def test_a_second_round_asks_a_new_site_and_the_repaired_text(world: Any, monkeypatch: Any) -> None:
    run = world["run"]
    export(world, batch_size=2)
    record(world, "r1-b0001", answers())
    R.import_round(run, world["handoff"])
    new = "dddddddd-0000-4000-8000-000000000004"
    now = exported()
    now["site"][0]["description"] = "Alpha Fort is a hillfort with two earthen banks."
    now["site"][0]["description_check"] = None
    now["site"].append(
        site(
            new, "Delta", description="Delta is a tomb.", description_provenance={"lane": "L"},
            card="A tomb of stone", picture=picture("delta.jpg", None),
        )
    )  # fmt: skip
    reading(monkeypatch, now)
    assert R.snapshot(run)["count"] == 4
    world["handoff"] = world["handoff"].with_name("handoff-2")
    assert export(world, sites=[A, new])["sites"] == 2
    part = (run / "packets/r2-b0001/PART-1.txt").read_text(encoding="utf-8")
    assert "[1] Alpha Fort is a hillfort with two earthen banks." in part
    assert "three stone banks" not in part and "Delta is a tomb." in part
    given = [
        answered(description={"coherent": True, "sentences": [1]}),
        {
            **good(), "site_id": new, "description": {"coherent": True, "sentences": [1]},
            "card": {"claims": ["A tomb of stone"]},
        },
    ]  # fmt: skip
    assert record(world, "r2-b0001", given)["recorded"] == 2
    R.import_round(run, world["handoff"])
    now_open = R.latest(R.reviewed(run))
    assert {sid: row["round"] for sid, row in now_open.items()} == {A: 2, B: 1, new: 2}
    assert QU.finding_status(now_open[A]["aspects"]["period"]) is None  # wrong in round 1
    assert now_open[new]["read_at"] == "2026-12-24 21:00:00+00"


def test_an_open_round_keeps_its_article_beside_a_later_one(world: Any) -> None:
    """The cache's article changed between two rounds that ask the same site: each batch is checked
    against the text its agent could read, and pruning one leaves the other's."""
    run, first = world["run"], world["handoff"]
    export(world, sites=[A])
    wiki = world["sources"]["wiki"].root
    page = json.loads((wiki / "en/0.json").read_text(encoding="utf-8"))
    write_json(wiki / "en/0.json", {**page, "text": page["text"].replace("forty", "sixty")})
    world["sources"]["wiki"] = WikiIndex.load(wiki)
    write_snapshot(run, 2, list(world["rows"].values()))
    second = world["handoff"] = first.with_name("handoff-2")
    export(world, sites=[A])

    given = answers()[:1]  # quotes "hoard of forty coins"
    world["handoff"] = first
    assert record(world, "r1-b0001", given)["recorded"] == 1
    R.import_round(run, first)
    R.prune(run)
    assert not (run / "articles/r1-b0001").exists()
    world["handoff"] = second
    assert "not in the packet" in record(world, "r2-b0001", given)["problems"][0]
    given[0]["period"]["quote"] = "hoard of sixty coins"
    assert record(world, "r2-b0001", given)["recorded"] == 1
    named = f"Full article: {run.as_posix()}/articles/r2-b0001/{A}-1.txt"
    assert named in (run / "packets/r2-b0001/PART-1.txt").read_text(encoding="utf-8")
    assert Path(named.removeprefix("Full article: ")).exists()


def test_an_id_that_is_no_visible_site_is_refused(world: Any) -> None:
    with pytest.raises(R.ReviewError, match="no visible site"):
        export(world, sites=["dddddddd-0000-4000-8000-000000000004"])


def test_a_file_of_another_size_is_not_the_shown_picture(world: Any) -> None:
    row = copy.deepcopy(world["rows"][A])
    row["picture"]["file_size_bytes"] = 1
    assert R._local_picture(row, world["sources"]["store"]) is None
    row["picture"]["file_size_bytes"] = None
    assert str(R._local_picture(row, world["sources"]["store"])).endswith("aaaaaaaa/alpha.jpg")


def test_the_brief_names_files_that_exist_and_the_registered_model(world: Any) -> None:
    export(world, batch_size=2)
    with pytest.raises(R.ReviewError, match="run `pictures` first"):
        R.brief(world["run"], world["handoff"], "r1-b0001")
    assert R.pictures(world["run"])["drawn"] == 1
    assert R.pictures(world["run"])["drawn"] == 0
    text = R.brief(world["run"], world["handoff"], "r1-b0001")
    assert text.startswith(QU.rules(R.rounds(world["run"])[0]["types"])[:200])
    for line in text.splitlines():
        if line.startswith("  ") and line.endswith((".txt", ".jpg")) and "/" in line:
            assert Path(line.strip()).exists(), line
    assert f"--model {MODEL}" in text and "--batch-id r1-b0001" in text


def test_a_sheet_cut_off_while_it_was_saved_is_drawn_again(world: Any, monkeypatch: Any) -> None:
    from PIL import Image

    export(world, batch_size=2)
    save = Image.Image.save

    def broken(self: Any, target: Any, **options: Any) -> None:
        Path(target).write_bytes(b"half a sheet")
        raise OSError("the laptop stops here")

    monkeypatch.setattr(Image.Image, "save", broken)
    with pytest.raises(OSError, match="stops here"):
        R.pictures(world["run"])
    monkeypatch.setattr(Image.Image, "save", save)
    assert R.pictures(world["run"])["drawn"] == 1
    with Image.open(world["run"] / "sheets/r1-b0001-1.jpg") as sheet:
        sheet.load()
        assert (sheet.format, sheet.size) == ("JPEG", (1560, 780))


def test_one_bad_answer_records_nothing_and_every_problem_is_named(world: Any) -> None:
    export(world, batch_size=2)
    given = answers()
    given[0]["name"] = {"status": "wrong"}
    out = record(world, "r1-b0001", [given[0], {**given[1], "site_id": C}])
    assert out["recorded"] == 0
    text = "\n".join(out["problems"])
    assert f"{C}: not a site of batch r1-b0001" in text
    assert "SITE 2 Beta: no answer" in text
    assert "SITE 1 Alpha Fort: name:" in text
    assert not any(
        (world["handoff"] / OH.answer_relpath("r1-b0001", QU.STAGE, sid)).exists() for sid in (A, B)
    )


def test_only_the_registered_model_answers(world: Any) -> None:
    export(world, batch_size=2)
    with pytest.raises(ValueError, match="claude-opus-5-6"):
        record(world, "r1-b0001", answers(), model="claude-opus-5-5")


def test_a_recorded_answer_is_not_replaced(world: Any) -> None:
    export(world, batch_size=2)
    assert record(world, "r1-b0001", answers())["new"] == 2
    assert record(world, "r1-b0001", answers())["new"] == 0
    given = answers()
    given[0]["period"] = "ok"
    assert "another answer is recorded" in record(world, "r1-b0001", given)["problems"][0]


def test_import_findings_and_prune(world: Any, tmp_path: Path, capsys: Any) -> None:
    run = world["run"]
    export(world, batch_size=2)
    R.pictures(run)
    record(world, "r1-b0001", answers())
    made = R.import_round(run, world["handoff"])
    assert (made["imported"], made["open_batches"]) == (2, 1)
    assert made["findings"]["period:wrong"] == 1 and made["findings"]["card:missing"] == 1
    assert R.import_round(run, world["handoff"])["imported"] == 0
    row = R.reviewed(run)[0]
    assert RO.role_of(row["by"]) == QU.ROLE
    assert row["model"] == OH.ANSWER_MODELS[MODEL] and row["at"] == "2026-12-22T10:00:00+00:00"

    ids = tmp_path / "ids.txt"
    argv = ["findings", "--run", str(run), "--aspect", "period", "--status", "wrong"]
    assert R.main([*argv, "--ids", str(ids)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "findings": 1, "sites": 1, "by": {"period:wrong": 1},
    }  # fmt: skip
    assert ids.read_text(encoding="utf-8") == f"{A}\n"
    assert R.main(["findings", "--run", str(run), "--aspect", "needs_web"]) == 0
    assert json.loads(capsys.readouterr().out)["sites"] == 1

    assert R.prune(run)["batches_imported"] == 1
    assert not (run / "packets/r1-b0001").exists() and not (run / "sheets/r1-b0001-1.jpg").exists()
    assert (run / "packets/r1-b0002/PART-1.txt").exists()
    assert (run / R.REVIEW).exists() and (run / "ORDER-1.jsonl").exists()


def review_row(sid: str, number: int, **aspects: Any) -> dict[str, Any]:
    entries = {aspect: {"status": statuses[0]} for aspect, statuses in QU.ASPECTS.items()}
    return {
        "site_id": sid, "name": sid[:1], "round": number, "at": f"2026-12-2{number}T00:00:00+00:00",
        "aspects": {**entries, **aspects}, "needs_web": [],
    }  # fmt: skip


def test_findings_come_from_the_latest_round_and_filter_by_reason() -> None:
    bad = {
        "status": "wrong",
        "claims": [
            {"claim": "x", "status": "ok"},
            {"claim": "y", "status": "wrong", "why": "contradicted"},
            {"claim": "z", "status": "unclear", "why": "misleading"},
        ],
    }
    rows = [review_row(A, 1, name={"status": "wrong"}), review_row(A, 2, card=bad)]
    assert [f["aspect"] for f in R.findings(rows)] == ["card"]
    assert [p["claim"] for p in R.findings(rows)[0]["findings"]] == ["y", "z"]
    assert [p["claim"] for p in R.findings(rows, why="misleading")[0]["findings"]] == ["z"]
    assert R.findings(rows, why="hedge_lost") == []


def test_the_command_line_exports_and_records_through_a_file(
    world: Any, tmp_path: Path, capsys: Any
) -> None:
    run, handoff = str(world["run"]), str(world["handoff"])
    base = ["--run", run, "--handoff", handoff]
    assert R.main(["export", *base, "--batch-size", "2", "--batches", "1", *world["args"]]) == 0
    assert json.loads(capsys.readouterr().out)["sites"] == 2
    file = tmp_path / "answers.json"
    who = ["--batch-id", "r1-b0001", "--answered-by", "agent-1", "--model", MODEL]
    write_json(file, answers()[:1])
    assert R.main(["record", *base, *who, "--file", str(file)]) == 1
    out = capsys.readouterr()
    assert json.loads(out.out) == {"recorded": 0, "problems": 1} and "no answer" in out.err
    write_json(file, answers())
    assert R.main(["record", *base, *who, "--file", str(file)]) == 0
    assert json.loads(capsys.readouterr().out)["recorded"] == 2


def test_the_role_is_registered_to_opus_at_high_effort() -> None:
    assert (RO.role(QU.ROLE).model, RO.role(QU.ROLE).effort) == (MODEL, "high")
