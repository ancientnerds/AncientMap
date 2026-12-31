# SPDX-License-Identifier: AGPL-3.0-only
"""What the film studio's delivery has to be (docs/procedures/FILM_KNOWLEDGE.md)."""

from __future__ import annotations

from copy import deepcopy

import pytest

from pipeline.lyra.film_knowledge_rules import (
    DeliveryRefused,
    Withdrawal,
    no_evidence,
    quotations,
    quoted_at,
    read_delivery,
    site_prefix_of_page,
    spoken_lines,
    stands_not_alone,
    work_of,
)
from tests.film_delivery import BOOK, FILM, ROWS, SCAN, SITE_PAGE, SOURCE, delivery, ledger


def _problems(payload) -> list[str]:
    with pytest.raises(DeliveryRefused) as refused:
        read_delivery(payload)
    return refused.value.problems


def _changed(path: str, value) -> dict:
    payload = deepcopy(delivery())
    *way, last = path.split(".")
    target = payload
    for step in way:
        target = target[step]
    target[last] = value
    return payload


def test_a_good_delivery_becomes_facts_beside_their_evidence():
    got = read_delivery(delivery())
    first, second = got.facts
    assert (got.film, got.site_prefix, got.received) == (FILM, "5a3b1e00", 4)
    assert first.statement.startswith("In 1911") and "keeper's room" in first.claim
    assert first.quotes == ["then set the tin lamp on the shelf"]
    assert first.urls == [BOOK, SCAN]
    assert (first.proof, first.spoken_in, first.contested) == ("quote_found", [2], False)
    assert (second.proof, second.spoken_in, second.contested) == ("read_on_scan", [1, 2], True)
    assert [(r.fact_id, r.reason) for r in got.refused] == [
        ("x2", "status is 'not confirmed', not confirmed")
    ]
    assert [r.fact_id for r in got.left_out] == ["x1"]


@pytest.mark.parametrize(
    ("path", "value", "problem"),
    [
        ("order.project", "other", "order.project is 'other'"),
        ("order.slug", "another-film", "order.slug is 'another-film'"),
        ("order.script_sha256", "0" * 64, "not the text the owner approved"),
        ("order.words", {}, "order.words.text: Field required"),
        ("order.words", {"text": {"words": "ja", "date": "x"}}, "order.words.text.date"),
        ("order.words", {"text": {"words": " ", "date": "2026-12-31"}}, "order.words.text.words"),
        ("order.words", {"text": {"words": "ja", "date": "2099-01-01"}}, "lies in the future"),
        ("order.title", "  ", "order.title"),
        ("withdrawn", "  ", "withdrawn: String should have at least 1"),
        ("film", "Sample Hill", "film is no slug"),
        ("site_page", "https://example.org/sites/norway/x-5a3b1e00", "site_page is no address"),
        ("video", {"youtube_id": "short", "public_at": "2027-01-05T16:00:00Z"}, "youtube_id"),
        ("video", {"youtube_id": "a" * 11, "public_at": "2027-01-05T16:00:00"}, "no time zone"),
        (
            "site_page",
            "https://[ancientnerds.com/sites/norway/x-5a3b1e00",
            "site_page is no address",
        ),
        ("ledger_csv", "id,claim\nc1,x\n", "the ledger lacks the column source"),
        ("ledger_csv", ledger([]), "the ledger has no rows"),
        ("ledger_csv", ledger([]), "the script names c1"),
        ("knowledge.left_out", [], "row x1 is confirmed and stands neither"),
        ("script", "A line | zz9\n", "the script names zz9"),
        ("surprise", 1, "surprise: Extra inputs"),
        ("script", "half \ud83d", "half a character"),
        ("order.title", "a\x00b", "NUL"),
    ],
)
def test_a_delivery_that_is_no_approved_film_of_ours_is_refused(path, value, problem):
    assert any(problem in found for found in _problems(_changed(path, value)))


def test_a_ledger_that_no_csv_reader_can_hold_is_named_as_one():
    (problem,) = _problems(
        delivery(ledger_csv=ledger([{**ROWS[0], "claim": "x" * 140_000}, *ROWS[1:]]))
    )
    assert problem.startswith("the ledger is no CSV near line")


def test_every_reason_is_named_at_once():
    payload = _changed("order.project", "other")
    payload["order"]["script_sha256"] = "0" * 64
    payload["knowledge"]["facts"].append(
        {"id": "nope", "statement": "A statement of nothing.", "contested": False}
    )
    payload["knowledge"]["left_out"].append({"id": "c1", "reason": "twice"})
    payload["knowledge"]["page_notes"][0]["fact_ids"] = ["x1"]
    found = " / ".join(_problems(payload))
    for part in ("other", "script_sha256", "knowledge names nope", "c1 2 times", "names x1"):
        assert part in found


def test_a_row_twice_in_the_ledger_is_refused():
    assert "the ledger has row c2 twice" in _problems(
        _changed("ledger_csv", ledger([*ROWS, dict(ROWS[1])]))
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"status": "candidate"}, "status is 'candidate'"),
        ({"status": ""}, "status is 'empty'"),
        ({"claim": " "}, "no claim"),
        ({"url": ""}, "no address"),
        ({"url": "ledger p. 3"}, "no web address"),
        ({"url": "https://baike.baidu.com／item/x"}, "no web address"),
        ({"url": "https://[archive.org/details/x"}, "no web address"),
        ({"url": "https://en.wikipedia.org/wiki/Sample_Hill"}, "only source is Wikipedia"),
        ({"url": "https://en.wikipedia.org/wiki/X https://www.reddit.com/r/x"}, "Wikipedia or on"),
        ({"source": " "}, "no source named"),
        ({"source": "own calculation from c2 and x1"}, "our own work with row c2, x1"),
        ({"url": f"{BOOK} https://www.ancientnerds.com/sites/x"}, "ours"),
        ({"url": "https://www.ancient-origins.net/x"}, "blocked"),
    ],
)
def test_a_row_that_is_no_evidence_is_refused_with_its_reason(change, reason):
    assert reason in (no_evidence({**ROWS[0], **change}, ["c1", "c2", "x1"]) or "")


@pytest.mark.parametrize("other", ["https://en.wikipedia.org/wiki/X", "https://www.reddit.com/r/x"])
def test_an_address_that_is_no_source_beside_one_that_is(other):
    rows = [{**ROWS[0], "url": f"{other} {BOOK}"}, *ROWS[1:]]
    assert no_evidence(rows[0], []) is None
    urls = read_delivery(delivery(ledger_csv=ledger(_with_year(rows)))).facts[0].urls
    # Readers link the first address. A blocked one can be the original with a copy behind it.
    assert urls == ([BOOK, other] if "wikipedia" in other else [other, BOOK])


def _with_year(rows):
    return [{**rows[0], "claim": f"{rows[0]['claim']}, in 1911"}, *rows[1:]]


def test_a_row_is_counted_once_when_it_is_left_out_and_not_confirmed():
    payload = delivery()
    payload["knowledge"]["left_out"].append({"id": "x2", "reason": "nobody says so"})
    got = read_delivery(payload)
    assert len(got.facts) + len(got.left_out) + len(got.refused) == got.received == 4


@pytest.mark.parametrize(
    ("urls", "quotes", "work"),
    [
        ([BOOK], ["a", "b"], BOOK),
        ([BOOK, f"https://web.archive.org/web/2020/{BOOK}"], ["a", "b"], BOOK),
        ([BOOK, SCAN], ["a"], BOOK),
        ([BOOK, SCAN], ["a", "b"], None),
        (["https://web.archive.org/web/2020/https://example.org/x"], ["a"], "https://web.archive.org/web/2020/https://example.org/x"),
    ],
)  # fmt: skip
def test_nobody_gets_the_words_of_another_work(urls, quotes, work):
    assert quoted_at(urls, quotes) == work


@pytest.mark.parametrize(
    ("source", "work"),
    [
        (SOURCE, "J. Doe, A Walk to Sample Hill"),
        ("J. Doe, Walks, book 5, chapter 104, translation A. Roe, vol. III, 1922, p. 117, note 2", "J. Doe, Walks, book 5, translation A. Roe, vol. III, 1922"),
        ("J. Doe, 'Lamps', Journal of Lamps 16 (2008), no. 6, pp. 798-805", "J. Doe, 'Lamps', Journal of Lamps 16 (2008), no. 6"),
        ("J. Doe, Lamps, 14 May 2026, caption of fig. 1", "J. Doe, Lamps, 14 May 2026"),
        ("The Page family of Sample Hill, 3 May 1911", "The Page family of Sample Hill, 3 May 1911"),
        ("p. 12", "p. 12"),
    ],
)  # fmt: skip
def test_the_name_of_a_work_carries_no_page_of_one_row(source, work):
    assert work_of(source) == work


def test_a_withdrawal_needs_the_film_and_the_reason_and_nothing_else():
    assert read_delivery({"film": FILM, "withdrawn": " his yes is gone "}) == Withdrawal(
        FILM, "his yes is gone"
    )
    broken = delivery(withdrawn="his yes is gone", script="another text")
    del broken["order"]["words"]
    assert isinstance(read_delivery(broken), Withdrawal)


def _notes(*changes):
    payload = delivery()
    note = payload["knowledge"]["page_notes"][0]
    payload["knowledge"]["page_notes"] = [{**note, **change} for change in changes]
    got = read_delivery(payload)
    return len(got.notes), [refused.reason for refused in got.refused_notes]


def test_a_page_note_without_ground_is_refused_and_the_rest_goes_in():
    ledger_says_no = {"fact_ids": ["c1", "x2"], "note": "a"}
    payload = delivery()
    payload["knowledge"]["facts"].append(
        {"id": "x2", "statement": "The guide of J. Doe may have been a sailor.", "contested": True}
    )
    payload["knowledge"]["page_notes"][0] |= ledger_says_no
    got = read_delivery(payload)
    assert got.notes == [] and len(got.facts) == 2
    assert [r.reason for r in got.refused_notes] == ["it rests on row x2, which did not go in"]

    kept, reasons = _notes({"kind": "contradicts"}, {"page_says": "Words of the page."})
    assert kept == 0 and "it contradicts" in reasons[0] and "no words" in reasons[1]
    kept, reasons = _notes({"note": "a"}, {"note": "b"}, {"note": "c"})
    assert kept == 2 and reasons == ["the page may lack 2 things at most, this is one more"]


@pytest.mark.parametrize(
    ("statement", "reason"),
    [
        ("x" * 19, "letters"),
        ("x" * 601, "letters"),
        ("At Sample Hill the film shows a guide with a lamp.", "speaks of the film"),
        ("Our script calls the guide of J. Doe a sailor.", "speaks of the film"),
        ("A voice-over at Sample Hill names the guide.", "speaks of the film"),
        ("J. Doe says of the guides what row c2 says too.", "names row c2"),
        ("The guides of J. Doe lit the room in 1875.", "number 1875"),
    ],
)
def test_a_statement_that_does_not_stand_alone_is_refused(statement, reason):
    assert reason in (stands_not_alone(statement, ROWS[0], ["c1", "c2"]) or "")


@pytest.mark.parametrize(
    "statement",
    [
        "x" * 20,
        "x" * 600,
        "The script of the island survives on wooden boards.",
        "At Sample Hill the short inscription beside the door names a king.",
        "J. Doe tells of the lamp on page 57 of the book.",
    ],
)
def test_a_statement_about_a_writing_a_short_text_or_a_page_is_none_about_our_film(statement):
    assert stands_not_alone(statement, ROWS[0], ["c1", "c2"]) is None


def test_a_number_may_stand_in_the_claim_the_source_or_the_date_of_the_row():
    row = {**ROWS[0], "claim": "They lit the room", "source": "J. Doe, 1912", "as_of": "2026-12-30"}
    assert stands_not_alone("J. Doe printed the walk in 1912, as read in 2026.", row, []) is None
    assert "number 1911" in (stands_not_alone("J. Doe walked there in 1911.", row, []) or "")


def test_a_number_may_be_written_with_or_without_its_separator():
    row = {**ROWS[0], "claim": "He counted 27,000 steps and 1.200 stones"}
    assert stands_not_alone("The digger counted 27000 steps and 1,200 stones.", row, []) is None


@pytest.mark.parametrize(
    ("claim", "quotes"),
    [
        ("the king's face, the sailors' boat, no quotation", []),
        ("one of 'the gardener’s new gloves', and 'heavy'", ["the gardener’s new gloves", "heavy"]),
        ("He asked (in 1897: 'why?') and left", ["why?"]),
        ("'He said that the king's men came', she writes", ["He said that the king's men came"]),
        ("The hall: '他们点亮2盏灯， 走了3个小时'", ["他们点亮2盏灯， 走了3个小时"]),
    ],
)
def test_quotations_are_read_past_apostrophes(claim, quotes):
    assert quotations(claim) == quotes


def test_headings_and_empty_lines_are_no_spoken_lines():
    assert spoken_lines("# Part one\n\nOne. | a1\nTwo.\nThree. | a1 b2 a1\n") == {
        "a1": [1, 3],
        "b2": [3],
    }


def test_only_a_site_page_of_ours_has_a_site():
    assert site_prefix_of_page(SITE_PAGE) == "5a3b1e00"
    assert site_prefix_of_page(
        "https://ancientnerds.com/sites/t%C3%BCrkiye/sample-bay-5a3b1e01"
    ) == ("5a3b1e01")
    for other in ("https://ancientnerds.com/journal/x-5a3b1e00", "https://ancientnerds.com/", ""):
        assert site_prefix_of_page(other) is None
