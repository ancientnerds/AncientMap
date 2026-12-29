# SPDX-License-Identifier: AGPL-3.0-only
"""What the reviewer edits and decides is what the paper stores and publishes."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes import theo
from api.services import theo_blocks
from tests.fake_sql import RecordingSession, sql_of

REQ = "11111111-2222-3333-4444-555555555555"
FIRST = "A survey measured the third monolith in the Baalbek quarry in 2014 [1]."
SECOND = "Both blocks were cut from the bed that supplied the temple podium [2]."
SURVEY = "[1] Baalbek quarry survey — https://a.example/survey (accessed 2026-09-01) [Academic]"
BEDS = (
    "[2] Abdul Massih, J. (2016). Limestone beds of the Beqaa. Antiquity. "
    "DOI: 10.1000/beds (accessed 2026-08-14)"
)
REFERENCES = f"## References\n\n{SURVEY}\n{BEDS}\n"
FIGURE = f"![Quarry block](/data/research-images/{REQ}/p1.jpg)"


def paper(*body: str) -> str:
    return "\n\n".join(["# The Baalbek Trilithon", *body, REFERENCES])


class Draft(RecordingSession):
    """One stored paper. An UPDATE replaces its result, as the table row would."""

    def __init__(self) -> None:
        self.row = SimpleNamespace(
            id=REQ, user_id="owner", status="completed", is_public=False, question="Why?"
        )
        super().__init__(
            {"UPDATE research_requests": [self.row], "FROM research_requests": [self.row]}
        )

    def store(self, report: str, **result) -> None:
        self.row.result_json = json.dumps(
            {"report": report, "title": "Trilithon", "quality_score": {"passed": True}, **result}
        )

    def execute(self, stmt, params=None):
        answer = super().execute(stmt, params)
        if "UPDATE research_requests" in sql_of(stmt):
            self.row.result_json = params["result"]
        return answer

    @property
    def result(self) -> dict:
        return json.loads(self.row.result_json)


@pytest.fixture
def draft(monkeypatch) -> Draft:
    session = Draft()
    monkeypatch.setattr(theo, "get_session", lambda: session)

    async def researcher(user):
        return ["researcher"]

    monkeypatch.setattr(theo, "_require_fresh_researcher", researcher)
    monkeypatch.setattr("api.cardgame.achievements.check_achievements", lambda *args: None)
    return session


@pytest.fixture
def client(draft):
    app = FastAPI()
    app.include_router(theo.router)
    app.dependency_overrides[theo.get_current_user] = lambda: SimpleNamespace(
        id=1, discord_id="owner", username="Reviewer"
    )
    with TestClient(app) as test_client:
        yield test_client


def blocks_of(client) -> dict:
    return client.get(f"/research/{REQ}/blocks").json()


def decide(client, text: str, state: str, content: str | None = None):
    """Decide on the block that holds `text`, as the editor does."""
    listed = blocks_of(client)
    block = next(b for b in listed["blocks"] if text in b["content"])
    return client.patch(
        f"/research/{REQ}/section",
        json={
            "block_id": block["block_id"],
            "state": state,
            "expected_version": listed["version"],
            "content": content,
        },
    )


def approve_pending(client) -> None:
    for block in blocks_of(client)["blocks"]:
        if block["content"].startswith("## References"):
            return
        if block["state"] == "pending":
            assert decide(client, block["content"], "approved").status_code == 200


def published(client) -> str:
    response = client.post(f"/research/{REQ}/publish?dry_run=1")
    assert response.status_code == 200, response.text
    return response.json()["published_report"]


@pytest.mark.parametrize("old", [FIRST, SECOND], ids=["before-paragraph", "before-references"])
def test_an_edited_paragraph_stays_apart_from_the_next_block(client, draft, old):
    draft.store(paper(FIRST, SECOND))
    new = old.replace("the", "one", 1)

    assert decide(client, old, "edited", new).status_code == 200

    expected = paper(FIRST, SECOND).replace(old, new).strip()
    assert draft.result["report"].strip() == expected
    approve_pending(client)
    assert published(client).strip() == expected


def test_a_heading_turned_into_text_stays_apart_from_its_neighbours(client, draft):
    draft.store(paper(f"{FIRST}\n## The quarry\n{SECOND}"))
    heading = "The quarry was open for a long time after the survey [1]."

    assert decide(client, "## The quarry", "edited", heading).status_code == 200

    assert draft.result["report"].strip() == paper(FIRST, heading, SECOND).strip()


def test_publication_follows_the_renumbered_citations_of_an_edit(client, draft):
    draft.store(paper(FIRST, SECOND))
    # Only the second source is still cited, so it becomes [1].
    edit = "A survey measured the third monolith in the Baalbek quarry in 2014 [2]."
    response = decide(client, FIRST, "edited", edit)

    renumbered = edit.replace("[2]", "[1]")
    shown = response.json()["blocks"][1]
    assert shown["state"] == "edited"
    assert shown["content"].strip() == renumbered
    assert shown["edited_content"] == shown["content"]
    approve_pending(client)
    assert renumbered in published(client)


def test_an_edit_of_two_paragraphs_is_published_once(client, draft):
    draft.store(paper(FIRST, SECOND))
    added = "The stone of the pregnant woman lies a short walk to the south [1]."
    response = decide(client, FIRST, "edited", f"{FIRST}\n\n{added}")

    # The added paragraph is its own block with its own decision.
    assert [b["state"] for b in response.json()["blocks"][:4]] == [
        "pending",
        "edited",
        "pending",
        "pending",
    ]
    approve_pending(client)
    assert published(client).strip() == paper(FIRST, added, SECOND).strip()


@pytest.mark.parametrize("neighbour", ["before", "after"])
def test_an_edit_that_joins_a_neighbour_decides_on_nothing_else(client, draft, neighbour):
    item = "- The podium stands on three courses of the same stone [1]."
    body = [item, FIRST, SECOND] if neighbour == "before" else [SECOND, FIRST, item]
    draft.store(paper(*body))
    assert decide(client, "The podium stands", "rejected").status_code == 200

    response = decide(client, FIRST, "edited", f"- {FIRST}")

    # CommonMark reads both items as one list. Nobody decided on that block yet.
    listed = response.json()
    assert listed["version"] == 2
    states = {b["kind"]: b["state"] for b in listed["blocks"][1:3]}
    assert states == {"list": "pending", "paragraph": "pending"}
    assert client.post(f"/research/{REQ}/publish?dry_run=1").status_code == 409


def test_an_earlier_approval_does_not_publish_an_undecided_edit(client, draft):
    item = "- The podium stands on three courses of the same stone [1]."
    draft.store(paper(item, FIRST, SECOND), approved_by="Reviewer")
    # The edit joins the list before it, so the review starts without a decision.
    assert decide(client, FIRST, "edited", f"- {FIRST}").status_code == 200
    assert draft.result["section_approvals"]["decisions"] == []

    assert client.post(f"/research/{REQ}/publish?dry_run=1").status_code == 409


def test_an_edit_does_not_hand_its_decision_to_an_identical_paragraph(client, draft):
    draft.store(paper(FIRST, FIRST))
    assert decide(client, FIRST, "rejected").status_code == 200

    response = decide(client, FIRST, "edited", FIRST.replace("survey", "team"))

    assert [b["state"] for b in response.json()["blocks"][1:3]] == ["edited", "pending"]


@pytest.mark.parametrize(
    "report, rejected, left",
    [
        (paper(FIGURE, FIRST, SECOND), FIRST, [FIGURE, SECOND]),
        (paper(f"{FIRST}\n## The quarry\n{SECOND}"), "## The quarry", [FIRST, SECOND]),
    ],
    ids=["after-figure", "tight-heading"],
)
def test_a_rejected_block_leaves_its_neighbours_apart(report, rejected, left):
    approvals = None
    for block in theo_blocks.split_paper_into_blocks(report):
        state = "rejected" if rejected in block.content else "approved"
        approvals = theo_blocks.upsert_decision(approvals, block.to_dict(), state, "r", "now")

    text = theo_blocks.compute_published_paper(report, None, approvals)["published_report"]

    assert rejected not in text
    assert "\n\n".join(left) in text


def test_an_older_decision_shows_and_publishes_the_stored_text(client, draft):
    # Before 2026-12-29 a decision kept the submitted text. The report had moved on.
    draft.store(paper(FIRST, SECOND))
    decide(client, FIRST, "edited", FIRST.replace("survey", "team"))
    result = draft.result
    result["section_approvals"]["decisions"][0]["edited_content"] = "Superseded [7]."
    draft.row.result_json = json.dumps(result)

    shown = blocks_of(client)["blocks"][1]
    approve_pending(client)

    assert shown["edited_content"] == shown["content"]
    assert "Superseded" not in published(client)


def test_an_edit_keeps_every_reference_as_it_was_written(client, draft):
    draft.store(paper(FIRST, SECOND))
    assert decide(client, FIRST, "edited", FIRST.replace("[1]", "[2] and [1]")).status_code == 200

    references = draft.result["report"].split("## References\n\n")[1].splitlines()
    assert references == [BEDS.replace("[2]", "[1]", 1), SURVEY.replace("[1]", "[2]", 1)]


def test_an_unreadable_reference_is_not_dropped(client, draft):
    book = "[3] A printed excavation report without any link"
    third = "The excavation layers date the quarry to the Roman period [3]."
    draft.store(f"{paper(FIRST, SECOND, third)}{book}\n")

    assert decide(client, FIRST, "edited", FIRST.replace("[1]", "[2]")).status_code == 200

    report = draft.result["report"]
    assert report.splitlines()[-1] == book
    # The other numbers stay too: without that entry no renumbering is safe.
    assert SECOND in report


def test_two_references_to_one_work_keep_their_own_numbers(client, draft):
    twin = BEDS.replace("[2]", "[3]", 1).replace("Limestone beds", "Reprint of the limestone beds")
    third = "The excavation layers date the quarry to the Roman period [3]."
    draft.store(f"{paper(FIRST, SECOND, third)}{twin}\n")

    assert decide(client, FIRST, "edited", FIRST.replace("survey", "team")).status_code == 200

    report = draft.result["report"]
    assert SECOND in report and third in report
    assert BEDS in report and twin in report


def test_grouped_citations_follow_the_renumbering(client, draft):
    third = "Ramps and capstans moved the stones to the podium [1, 2]."
    draft.store(paper(FIRST, SECOND, third))

    assert decide(client, FIRST, "edited", FIRST.replace("[1]", "[2]")).status_code == 200

    assert third.replace("[1, 2]", "[2] [1]") in draft.result["report"]
    assert SURVEY.replace("[1]", "[2]", 1) in draft.result["report"]


def test_an_edit_needs_text(client, draft):
    draft.store(paper(FIRST, SECOND))
    before = draft.row.result_json

    assert decide(client, FIRST, "edited", " \n ").status_code == 422
    assert draft.row.result_json == before


def test_publication_names_the_version_that_was_reviewed(client, draft):
    draft.store(paper(FIRST, SECOND))
    approve_pending(client)
    reviewed = blocks_of(client)["version"]
    # A second tab changes a decision after this one loaded the paper.
    assert decide(client, SECOND, "rejected").status_code == 200
    assert decide(client, SECOND, "approved").status_code == 200

    stale = client.post(f"/research/{REQ}/publish?dry_run=1&expected_version={reviewed}")
    current = client.post(f"/research/{REQ}/publish?dry_run=1&expected_version={reviewed + 2}")

    assert stale.status_code == 409
    assert "current is" in stale.json()["detail"]
    assert current.status_code == 200


def test_a_full_edit_starts_a_new_reviewed_version(client, draft):
    draft.store(paper(FIRST, SECOND))
    approve_pending(client)
    reviewed = blocks_of(client)["version"]
    # Every remaining block is approved, so only the version shows the removal.
    shorter = paper(FIRST).replace(f"\n{BEDS}", "")
    assert client.patch(f"/research/{REQ}", json={"report": shorter}).status_code == 200

    response = client.post(f"/research/{REQ}/publish?dry_run=1&expected_version={reviewed}")

    assert response.status_code == 409
    assert blocks_of(client)["version"] == reviewed + 1
