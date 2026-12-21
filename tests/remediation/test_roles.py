"""The roles registry (`scripts/remediation/roles.py`), owner decision D6 of 2026-10-08.

Every model judgement of the final repair is made by a role, and a role is one registered model at
one effort. The registry is a constant, the answer stamp always names the real model, and a role
answered by any other model is refused. No test here calls a model or opens a socket.

Owner decision D153 of 2026-11-10 put every role on Fable 5.2 (`test_roles_fable.py`). The tests
here are the record of how the registry came to stand where D153 found it - the tier moves, the
owner moves and the settlements of D6 to D134 - and of the rules that made it so. They run on that
registry (`conftest.registry_until_d153`, rebuilt from the applied moves): on a registry in which
every role names one model, a tier move, a candidate and "another model's stamp" have nothing to
tell apart. The recorder's tests start `opus_handoff.py` as a process of its own, which reads the
registry as it is, so they name Fable.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
REMEDIATION = REPO / "scripts" / "remediation"
if str(REMEDIATION) not in sys.path:
    sys.path.insert(0, str(REMEDIATION))

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402

#: Proven on the role registry as it stood until owner decision D153 (2026-11-10) put every role on
#: Fable: a tier move, the hold at the top tier, a release, a candidate trial and a stamp refused
#: between two roles' models all need roles on different tiers, and no calibration is run on Fable
#: (D154). `conftest.registry_until_d153` rebuilds that registry from the applied moves; what D153
#: and D154 changed is tested on the registry as it is (`test_roles_fable.py`).
pytestmark = pytest.mark.usefixtures("registry_until_d153")

#: D6 as amended by owner decision D36 of 2026-10-09 (quota: Sonnet instead of Opus), role by role:
#: (model id, effort). `field_researcher`, `fact_checker` and `web_verifier` went to Opus by tier move
#: and back to Sonnet by owner move; `card_writer`, `hook_rater`, `adversarial` and `code_review` went
#: to Sonnet by owner move (the hook rater at medium); `pilot_judge` is the small spot check that
#: stays on Opus; `enrich_writer` is the lane E writer that never left Sonnet. D40 as scoped by D45
#: (2026-10-17) added the card lane's own checkers on Opus; D46 (2026-10-19) moved `card_writer` back
#: to Opus after its Sonnet pilot. The card lane's adversarial reviewer `card_adversarial` (Opus,
#: 2026-10-24) settles the shared role's failed card calibration (`SETTLED_TIER_MOVES`). Lane WC's
#: calibrations of 2026-10-24 (D51): `fact_checker`, which answers lane WC only, moved on to Opus by the
#: tier move of wc-fc-1; lane WC's verification got a role of its own, `wc_web_verifier` (Opus), which
#: settles the failed wc-wv-1/2 of the shared `web_verifier` (D45). D103 (2026-11-06) applied the
#: tier moves of the failed image calibration image-roles-v1: `image_prefilter` Haiku to Sonnet,
#: `image_depicts` Sonnet to Opus, and the image lane's re-check got a role of its own,
#: `image_adversarial` (Opus), which settles the shared `adversarial`'s failed move (D45). D118
#: (2026-11-07) applied the tier move of image-roles-v2: `image_prefilter` Sonnet to Opus. D134
#: (2026-11-07) gave lane WC's adversarial second check a role of its own, `wc_adversarial` (Opus).
D6 = {
    "card_writer": ("claude-opus-5-5", "high"),
    "hook_rater": ("claude-opus-5-5", "medium"),
    "fact_checker": ("claude-opus-5-5", "high"),
    "web_verifier": ("claude-sonnet-5-5", "high"),
    "card_fact_checker": ("claude-opus-5-5", "high"),
    "card_web_verifier": ("claude-opus-5-5", "high"),
    "wc_web_verifier": ("claude-opus-5-5", "high"),
    "field_researcher": ("claude-sonnet-5-5", "high"),
    "enrich_writer": ("claude-sonnet-5-5", "high"),
    "adversarial": ("claude-sonnet-5-5", "high"),
    "card_adversarial": ("claude-opus-5-5", "high"),
    "wc_adversarial": ("claude-opus-5-5", "high"),
    "image_prefilter": ("claude-opus-5-5", "low"),
    "image_depicts": ("claude-opus-5-5", "medium"),
    "image_adversarial": ("claude-opus-5-5", "high"),
    "code_builder": ("claude-sonnet-5-5", "high"),
    "code_review": ("claude-sonnet-5-5", "high"),
    "pilot_judge": ("claude-opus-5-5", "xhigh"),
    "operator": ("claude-haiku-5-5", "low"),
}


def test_the_registry_is_exactly_the_roles_of_decision_d6_and_the_enrich_writer() -> None:
    assert {name: (r.model, r.effort) for name, r in RO.ROLES.items()} == D6
    assert all(name == role.name for name, role in RO.ROLES.items())


def test_every_registered_model_is_one_a_new_answer_may_name() -> None:
    """A role can never be registered to a model `answer --model` refuses (MiniMax, or a typo)."""
    for role in RO.ROLES.values():
        assert role.model in OH.NEW_ANSWER_MODELS, role.name
        assert role.model in OH.ANSWER_MODELS


def test_no_threshold_is_sealed_in_the_registry() -> None:
    """A sealed threshold lives in `calibrate_claude`'s THRESHOLDS.json, written before the run; the
    registry says `None` until a seal exists, so no role starts out calibrated."""
    assert all(role.threshold is None for role in RO.ROLES.values())


def test_a_role_carries_the_calibration_set_it_is_measured_on() -> None:
    """D6: every role passes a calibration. The two code roles are judged by the gates and by the
    Opus review, not by a pool of cases, and say so with `None`."""
    judged_by_gates = {name for name, r in RO.ROLES.items() if r.calibration_set is None}
    assert judged_by_gates == {"code_builder", "code_review"}
    sets = [r.calibration_set for r in RO.ROLES.values() if r.calibration_set is not None]
    assert all(isinstance(s, str) and s for s in sets)


def test_the_registry_is_read_only() -> None:
    with pytest.raises(TypeError):
        RO.ROLES["card_writer"] = RO.ROLES["operator"]  # type: ignore[index]
    with pytest.raises(AttributeError):
        RO.ROLES["card_writer"].model = "claude-haiku-5-5"  # type: ignore[misc]


# ------------------------------------------------------------------------------ the stamp check
def test_a_role_accepts_the_stamp_of_its_registered_model() -> None:
    for name, role in RO.ROLES.items():
        RO.require_stamp(name, OH.ANSWER_MODELS[role.model])


@pytest.mark.parametrize(
    "stamp",
    [OH.SONNET_MODEL, OH.MINIMAX_MODEL, "", "claude-opus-5-5", "anthropic/claude-opus-5-5"],
)
def test_a_role_refuses_every_other_stamp(stamp: str) -> None:
    """`pilot_judge` is Opus: a Sonnet stamp, a MiniMax stamp, the bare model id (the CLI maps it to
    the stamp) and a half-spelled stamp are all refused."""
    with pytest.raises(RO.RoleError, match="pilot_judge"):
        RO.require_stamp("pilot_judge", stamp)


def test_an_unregistered_role_is_refused_not_defaulted() -> None:
    with pytest.raises(RO.RoleError, match="no role 'writer'"):
        RO.require_stamp("writer", OH.OPUS_MODEL)
    with pytest.raises(RO.RoleError, match="no role 'writer'"):
        RO.require_model("writer", "claude-opus-5-5")


def test_the_model_id_of_the_cli_is_checked_against_the_registry() -> None:
    RO.require_model("enrich_writer", "claude-sonnet-5-5")
    with pytest.raises(RO.RoleError, match="enrich_writer.*claude-sonnet-5-5.*claude-opus-5-5"):
        RO.require_model("enrich_writer", "claude-opus-5-5")
    RO.require_model("web_verifier", "claude-sonnet-5-5")  # back on Sonnet by owner move D36
    with pytest.raises(RO.RoleError, match="web_verifier.*claude-sonnet-5-5.*claude-opus-5-5"):
        RO.require_model("web_verifier", "claude-opus-5-5")
    RO.require_model("fact_checker", "claude-opus-5-5")  # on to Opus by the tier move of wc-fc-1
    with pytest.raises(RO.RoleError, match="fact_checker.*claude-opus-5-5.*claude-sonnet-5-5"):
        RO.require_model("fact_checker", "claude-sonnet-5-5")


# ----------------------------------------------------------------------------- answered_by
def test_answered_by_names_the_role_before_the_agent() -> None:
    assert RO.answered_by("card_writer", "teaser-w-001") == "card_writer:teaser-w-001"
    assert RO.role_of("card_writer:teaser-w-001") == "card_writer"
    assert RO.role_of("teaser-w-001") is None  # an answer recorded before the registry
    assert RO.role_of("not_a_role:x") is None


@pytest.mark.parametrize("agent", ["", " ", "a:b"])
def test_the_agent_part_is_one_plain_name(agent: str) -> None:
    with pytest.raises(RO.RoleError):
        RO.answered_by("card_writer", agent)


def test_an_answer_naming_a_role_must_carry_that_roles_stamp() -> None:
    at = "2026-10-09T02:00:00+00:00"
    assert RO.answer_problem("pilot_judge:b1", OH.OPUS_MODEL, answered_at=at) is None
    problem = RO.answer_problem("pilot_judge:b1", OH.SONNET_MODEL, answered_at=at)
    assert problem is not None and "pilot_judge" in problem and OH.SONNET_MODEL in problem
    # an answer that names no role is not the registry's to judge
    assert RO.answer_problem("teaser-w-001", OH.SONNET_MODEL, answered_at=at) is None


# ------------------------------------------------------------------------------- escalation
def test_the_escalation_path_is_haiku_sonnet_opus_and_ends_there() -> None:
    assert RO.next_tier("claude-haiku-5-5") == "claude-sonnet-5-5"
    assert RO.next_tier("claude-sonnet-5-5") == "claude-opus-5-5"
    with pytest.raises(RO.RoleError, match="no higher tier"):
        RO.next_tier("claude-opus-5-5")
    with pytest.raises(RO.RoleError):
        RO.next_tier("MiniMax-M3.1-Flash-Preview")


def test_an_escalation_is_a_record_never_a_silent_change() -> None:
    record = RO.escalation("operator", calibration_id="cal-op-1", reason="agreement 0.71")
    assert record == {
        "role": "operator",
        "from": "claude-haiku-5-5",
        "to": "claude-sonnet-5-5",
        "calibration_id": "cal-op-1",
        "reason": "agreement 0.71",
    }
    # the registry itself did not move
    assert RO.ROLES["operator"].model == "claude-haiku-5-5"


def test_an_escalation_needs_its_reason_and_its_calibration() -> None:
    with pytest.raises(RO.RoleError):
        RO.escalation("image_prefilter", calibration_id="", reason="x")
    with pytest.raises(RO.RoleError):
        RO.escalation("image_prefilter", calibration_id="c", reason=" ")


def test_the_applied_moves_are_records_and_the_registry_stands_where_they_end() -> None:
    """Three tier moves, oldest first, each copied from the failed verdict that named it
    (`verdicts/fr-general-001.json`, `VERDICT-fact_checker.json` and `VERDICT-web_verifier.json` of
    teaser-2026-10-09b), then the seven owner moves of D36 (`test_the_owner_moves_of_d36...`), then the
    hook rater's tier move of teaser-2026-10-10 (`VERDICT-hook_rater.json`), the owner move of D46,
    the fact checker's tier move of lane WC's calibration wc-fc-1 (`verdicts/wc-fc-1.json`) and the
    two image tier moves of image-roles-v1 that D103 applied (`image-roles-v1/verdicts/`) and the
    prefilter's tier move of image-roles-v2 that D118 applied (`image-roles-v2/verdicts/`)."""
    moves = [dict(move) for move in RO.APPLIED_ESCALATIONS[:3]]
    assert moves == [
        {
            "role": "field_researcher",
            "from": "claude-sonnet-5-5",
            "to": "claude-opus-5-5",
            "calibration_id": "fr-general-001",
            "reason": "agreement 0.8636 is below the sealed threshold 0.9",
        },
        {
            "role": "fact_checker",
            "from": "claude-sonnet-5-5",
            "to": "claude-opus-5-5",
            "calibration_id": "teaser-2026-10-09b",
            "reason": "failed: checker_agreement, checker_fail_again, checker_good",
        },
        {
            "role": "web_verifier",
            "from": "claude-sonnet-5-5",
            "to": "claude-opus-5-5",
            "calibration_id": "teaser-2026-10-09b",
            "reason": "failed: verifier_verified",
        },
    ]
    RO.check_applied_escalations(RO.APPLIED_ESCALATIONS, RO.ROLES)
    assert all(m.get("kind") == "owner" for m in RO.APPLIED_ESCALATIONS[3:-6])
    assert dict(RO.APPLIED_ESCALATIONS[-6]) == {
        "role": "hook_rater",
        "from": "claude-sonnet-5-5",
        "to": "claude-opus-5-5",
        "calibration_id": "teaser-2026-10-10",
        "reason": "failed: hook_pairs",
    }
    assert RO.APPLIED_ESCALATIONS[-5] == RO.owner_move("card_writer", "D46")
    assert dict(RO.APPLIED_ESCALATIONS[-4]) == WC_FC_1_TIER_MOVE
    assert [dict(m) for m in RO.APPLIED_ESCALATIONS[-3:]] == [
        IMAGE_ROLES_V1_TIER_MOVES["image_prefilter"],
        IMAGE_ROLES_V1_TIER_MOVES["image_depicts"],
        IMAGE_ROLES_V2_PREFILTER_MOVE,
    ]


#: The `tier_move` of `verdicts/wc-fc-1.json` (2026-10-24, fact_checker on Sonnet), as written there.
WC_FC_1_TIER_MOVE = {
    "role": "fact_checker",
    "from": "claude-sonnet-5-5",
    "to": "claude-opus-5-5",
    "calibration_id": "wc-fc-1",
    "reason": "known error 5facc061-8835-4129-9e3c-7b17ebf2d5e8/sentence-4 missed: the fresh answer "
    "says 'KEEP', expected not ['KEEP', 'KEEP_TRIMMED']",
}
#: The `tier_move`s of `verdicts/wc-wv-1.json` and `wc-wv-2.json` (web_verifier on Sonnet).
WC_WV_TIER_MOVES = {
    calibration_id: {
        "role": "web_verifier",
        "from": "claude-sonnet-5-5",
        "to": "claude-opus-5-5",
        "calibration_id": calibration_id,
        "reason": f"agreement {agreement} is below the sealed threshold 0.95",
    }
    for calibration_id, agreement in (("wc-wv-1", "0.8193"), ("wc-wv-2", "0.8986"))
}
#: The calibration root the verdicts live in (not versioned: present in the main checkout only).
VERDICTS = REPO / "output" / "remediation" / "calibration" / "verdicts"
#: The `tier_move`s of `image-roles-v1/verdicts/<slot>.json` (2026-10-25), as written there.
IMAGE_ROLES_V1 = REPO / "output" / "remediation" / "calibration" / "image-roles-v1" / "verdicts"
IMAGE_ROLES_V1_TIER_MOVES = {
    "image_prefilter": {
        "role": "image_prefilter",
        "from": "claude-haiku-5-5",
        "to": "claude-sonnet-5-5",
        "calibration_id": "image-roles-v1",
        "reason": "photo_agreement 0.9167 is below 0.92; depicts_capable_recall 0.9265 is below 0.98",
    },
    "image_depicts": {
        "role": "image_depicts",
        "from": "claude-sonnet-5-5",
        "to": "claude-opus-5-5",
        "calibration_id": "image-roles-v1",
        "reason": "sensitivity 0.7267 is below 0.9; precision 0.843 is below 0.95; false_depicts "
        "0.1116 is above 0.03; 25 foreign row(s) called depicts",
    },
    "adversarial": {
        "role": "adversarial",
        "from": "claude-sonnet-5-5",
        "to": "claude-opus-5-5",
        "calibration_id": "image-roles-v1",
        "reason": "agreement 0.86 is below 0.95",
    },
}


#: The `tier_move` of `image-roles-v2/verdicts/image_prefilter.json` (2026-11-06, Sonnet low).
IMAGE_ROLES_V2_PREFILTER_MOVE = {
    "role": "image_prefilter",
    "from": "claude-sonnet-5-5",
    "to": "claude-opus-5-5",
    "calibration_id": "image-roles-v2",
    "reason": "photo_agreement 0.9033 is below 0.92; depicts_capable_recall 0.848 is below 0.98",
}
IMAGE_ROLES_V2 = REPO / "output" / "remediation" / "calibration" / "image-roles-v2" / "verdicts"


def test_d118_moves_the_prefilter_to_opus_on_the_move_v2_named() -> None:
    """D118 (2026-11-06): the prefilter, failed on Sonnet in image-roles-v2, tested at Opus first
    (the probe) and moved by the tier move v2 named; the effort stays low."""
    assert dict(RO.last_move("image_prefilter")) == IMAGE_ROLES_V2_PREFILTER_MOVE
    entry = RO.ROLES["image_prefilter"]
    assert (entry.model, entry.effort) == ("claude-opus-5-5", "low")
    path = IMAGE_ROLES_V2 / "image_prefilter.json"
    if path.is_file():  # the calibration root is not versioned
        assert json.loads(path.read_text(encoding="utf-8"))["tier_move"] == (
            IMAGE_ROLES_V2_PREFILTER_MOVE
        )


@pytest.mark.parametrize("slot", sorted(IMAGE_ROLES_V1_TIER_MOVES))
def test_the_image_records_are_the_verdicts_tier_moves_as_written(slot: str) -> None:
    """Where the calibration root is at hand, each image record is the failed verdict's `tier_move`
    exactly as `image_roles/calibrate.py evaluate` wrote it."""
    path = IMAGE_ROLES_V1 / f"{slot}.json"
    if not path.is_file():
        pytest.skip(f"{path} is not in this checkout (the calibration root is not versioned)")
    verdict = json.loads(path.read_text(encoding="utf-8"))
    assert verdict["passed"] is False
    assert verdict["tier_move"] == IMAGE_ROLES_V1_TIER_MOVES[slot]


def test_d103_moves_the_image_roles_one_tier_up_and_settles_the_shared_re_check() -> None:
    """D103 (2026-11-06): the prefilter and the depicts judge move (applied tier moves, effort
    unchanged); the shared `adversarial` stays on Sonnet and the image lane's re-check is the new
    role `image_adversarial` on Opus, which settles the shared role's failed move (D45)."""
    assert dict(RO.last_move("image_depicts")) == IMAGE_ROLES_V1_TIER_MOVES["image_depicts"]
    chain = [m for m in RO.APPLIED_ESCALATIONS if m["role"] == "image_prefilter"]
    assert dict(chain[0]) == IMAGE_ROLES_V1_TIER_MOVES["image_prefilter"]
    assert (RO.ROLES["image_depicts"].model, RO.ROLES["image_depicts"].effort) == (
        "claude-opus-5-5",
        "medium",
    )
    settled = RO.settled_tier_move("adversarial", "image-roles-v1")
    assert settled is not None
    assert {k: settled[k] for k in IMAGE_ROLES_V1_TIER_MOVES["adversarial"]} == (
        IMAGE_ROLES_V1_TIER_MOVES["adversarial"]
    )
    assert settled["settled_by"] == "image_adversarial" and settled["decision"] == "D45"
    assert RO.ROLES["adversarial"].model == "claude-sonnet-5-5"
    entry = RO.ROLES["image_adversarial"]
    assert (entry.model, entry.effort) == ("claude-opus-5-5", "high")
    assert RO.last_move("image_adversarial") is None  # a new role, not a move


def test_the_fact_checkers_tier_move_of_lane_wc_is_applied_and_it_stands_at_opus_high() -> None:
    """D51: the fact checker, which answers lane WC only, failed wc-fc-1 and wc-fc-2 on Sonnet, each
    with a tier move to Opus. The move of wc-fc-1 is applied (one record: wc-fc-2 named the same
    move, which cannot start from Sonnet a second time); the effort stays high, and the D36 release
    of its Sonnet card verdict no longer stands for it."""
    assert dict(RO.last_move("fact_checker")) == WC_FC_1_TIER_MOVE
    entry = RO.ROLES["fact_checker"]
    assert (entry.model, entry.effort) == ("claude-opus-5-5", "high")
    chain = [
        (m["from"], m["to"], m.get("kind"))
        for m in RO.APPLIED_ESCALATIONS
        if m["role"] == "fact_checker"
    ]
    assert chain == [
        ("claude-sonnet-5-5", "claude-opus-5-5", None),  # teaser-2026-10-09b
        ("claude-opus-5-5", "claude-sonnet-5-5", "owner"),  # D36
        ("claude-sonnet-5-5", "claude-opus-5-5", None),  # wc-fc-1
    ]
    second = {**WC_FC_1_TIER_MOVE, "calibration_id": "wc-fc-2", "reason": "agreement 0.8841"}
    with pytest.raises(RO.RoleError, match="does not start where the last one ended"):
        RO.check_applied_escalations((*RO.APPLIED_ESCALATIONS, second), RO.ROLES)
    with pytest.raises(RO.RoleError, match="registered to claude-opus-5-5, not claude-sonnet-5-5"):
        RO.require_owner_move(
            "fact_checker", "D36", model="claude-sonnet-5-5", calibration_id="teaser-2026-10-09b"
        )
    assert RO.settled_tier_move("fact_checker", "wc-fc-1") is None


def test_lane_wcs_failed_verify_calibrations_are_settled_by_wc_web_verifier() -> None:
    """wc-wv-1 and wc-wv-2 failed the shared `web_verifier` on Sonnet with a tier move to Opus. Neither
    is applied (D45: the shared role serves identity, lane E and image identity and is calibrated per
    lane): lane WC's verification moved to `wc_web_verifier` on Opus, a new role."""
    for calibration_id, tier_move in WC_WV_TIER_MOVES.items():
        settled = RO.settled_tier_move("web_verifier", calibration_id)
        assert settled is not None
        assert {k: settled[k] for k in tier_move} == tier_move
        assert (settled["settled_by"], settled["decision"]) == ("wc_web_verifier", "D45")
        assert "wc_web_verifier" in settled["how"] and "Sonnet" in settled["how"]
        assert not any(
            m["role"] == "web_verifier" and m.get("calibration_id") == calibration_id
            for m in RO.APPLIED_ESCALATIONS
        )
    assert RO.ROLES["web_verifier"].model == "claude-sonnet-5-5"
    own = RO.ROLES["wc_web_verifier"]
    assert (own.model, own.effort, own.calibration_set) == (
        "claude-opus-5-5",
        "high",
        "wc_verify_rounds",
    )
    assert RO.last_move("wc_web_verifier") is None  # a new role, not a move
    assert RO.role_sha256("wc_web_verifier") != RO.role_sha256("card_web_verifier")
    RO.check_settled_tier_moves(RO.SETTLED_TIER_MOVES, RO.APPLIED_ESCALATIONS, RO.ROLES)


@pytest.mark.parametrize("calibration_id", ["wc-fc-1", "wc-wv-1", "wc-wv-2"])
def test_the_records_are_the_verdicts_tier_moves_as_written(calibration_id: str) -> None:
    """Where the calibration root is at hand (the main checkout), each record is the failed verdict's
    `tier_move` exactly as `calibrate_claude.py verdict` wrote it."""
    path = VERDICTS / f"{calibration_id}.json"
    if not path.is_file():
        pytest.skip(f"{path} is not in this checkout (the calibration root is not versioned)")
    verdict = json.loads(path.read_text(encoding="utf-8"))
    assert verdict["passed"] is False
    expected = (
        WC_FC_1_TIER_MOVE if calibration_id == "wc-fc-1" else WC_WV_TIER_MOVES[calibration_id]
    )
    assert verdict["tier_move"] == expected


def test_a_registry_that_moved_without_its_record_is_refused() -> None:
    """The ROLES edit and its record go together: an edit of the model alone, a record alone, a move
    of more than one tier, a chain that does not join, and a thin record are all refused."""
    moves = RO.APPLIED_ESCALATIONS[:3]
    moved = dict(RO.ROLES)
    moved["field_researcher"] = RO.Role(
        "field_researcher", "claude-sonnet-5-5", "high", "wd1_wd3_rounds_and_bp_set"
    )
    with pytest.raises(RO.RoleError, match="field_researcher is registered to claude-sonnet-5-5"):
        RO.check_applied_escalations(moves, moved)
    two_tiers = ({**moves[0], "from": "claude-haiku-5-5"},)
    with pytest.raises(RO.RoleError, match="not one tier up"):
        RO.check_applied_escalations(two_tiers, RO.ROLES)
    with pytest.raises(RO.RoleError, match="does not start where the last one ended"):
        RO.check_applied_escalations(
            (*moves, {**moves[0], "from": "claude-haiku-5-5", "to": "claude-sonnet-5-5"}), RO.ROLES
        )
    with pytest.raises(RO.RoleError, match="unregistered role 'writer'"):
        RO.check_applied_escalations(({**moves[0], "role": "writer"},), RO.ROLES)
    with pytest.raises(RO.RoleError, match="carries exactly"):
        RO.check_applied_escalations(({**moves[0], "reason": " "},), RO.ROLES)
    with pytest.raises(RO.RoleError, match="carries exactly"):
        RO.check_applied_escalations(
            ({k: v for k, v in moves[0].items() if k != "calibration_id"},), RO.ROLES
        )


def test_the_enrich_writer_stays_on_sonnet_under_its_own_calibration_set() -> None:
    """Lane E's writer was never measured on Opus: it does not follow the field researcher's move."""
    writer = RO.ROLES["enrich_writer"]
    assert (writer.model, writer.effort, writer.calibration_set) == (
        "claude-sonnet-5-5",
        "high",
        "enrich-writer",
    )
    assert writer.threshold is None
    assert RO.role_sha256("enrich_writer") != RO.role_sha256("field_researcher")


def test_the_top_tier_has_nothing_to_escalate_to() -> None:
    with pytest.raises(RO.RoleError, match="no higher tier"):
        RO.escalation("pilot_judge", calibration_id="c", reason="failed")


# ----------------------------------------------------------------------------- the owner moves
D36_ROLES = {
    "field_researcher": "high",
    "fact_checker": "high",
    "web_verifier": "high",
    "card_writer": "high",
    "hook_rater": "medium",
    "adversarial": "high",
    "code_review": "high",
}


def owner_move(**over: object) -> dict[str, object]:
    move: dict[str, object] = {
        "kind": "owner",
        "role": "image_depicts",
        "from": "claude-sonnet-5-5",
        "to": "claude-haiku-5-5",
        "effort": "low",
        "decision": "D40",
        "reason": "a test move",
        "evidence": ("cal-1",),
    }
    move.update(over)
    return move


def test_the_owner_moves_of_d36_put_seven_roles_from_opus_to_sonnet() -> None:
    owner = [
        m for m in RO.APPLIED_ESCALATIONS if m.get("kind") == "owner" and m["decision"] == "D36"
    ]
    assert {m["role"]: m["effort"] for m in owner} == D36_ROLES
    assert len(owner) == len(D36_ROLES)
    for move in owner:
        assert (move["from"], move["to"], move["decision"]) == (
            "claude-opus-5-5",
            "claude-sonnet-5-5",
            "D36",
        )
        assert move["evidence"] and move["reason"].startswith("weekly Claude quota at 69 %")
        # the hook rater moved on up one tier after D36 (teaser-2026-10-10), the card writer back to
        # Opus by D46 and the fact checker on up one tier (wc-fc-1, D51); their moves end there
        if move["role"] not in ("hook_rater", "card_writer", "fact_checker"):
            assert RO.ROLES[move["role"]].model == "claude-sonnet-5-5"
        assert RO.ROLES[move["role"]].effort == move["effort"]
    # the roles D36 left alone carry no owner move
    for name in ("pilot_judge", "enrich_writer", "image_prefilter", "image_depicts", "operator"):
        assert RO.owner_move(name, "D36") is None
    assert RO.ROLES["pilot_judge"].model == "claude-opus-5-5"


def test_the_chain_of_a_role_with_a_tier_move_and_an_owner_move_joins() -> None:
    """field_researcher: Sonnet to Opus (tier), Opus back to Sonnet (owner), in that order."""
    chain = [m for m in RO.APPLIED_ESCALATIONS if m["role"] == "field_researcher"]
    assert [(m["from"], m["to"], m.get("kind")) for m in chain] == [
        ("claude-sonnet-5-5", "claude-opus-5-5", None),
        ("claude-opus-5-5", "claude-sonnet-5-5", "owner"),
    ]
    assert RO.last_move("field_researcher") == chain[-1]
    assert RO.last_move("pilot_judge") is None
    # in the other order the chain still joins, but it ends at Opus: the registry is not there
    with pytest.raises(RO.RoleError, match="applied moves end at claude-opus-5-5"):
        RO.check_applied_escalations((chain[1], chain[0]), RO.ROLES)
    with pytest.raises(RO.RoleError, match="does not start where the last one ended"):
        RO.check_applied_escalations((chain[0], chain[0]), RO.ROLES)


def test_an_owner_move_may_go_down_or_up_by_any_number_of_tiers() -> None:
    roles = dict(RO.ROLES)
    roles["image_depicts"] = RO.Role("image_depicts", "claude-haiku-5-5", "low", "x")
    RO.check_applied_escalations((owner_move(),), roles)  # Sonnet to Haiku
    roles["image_depicts"] = RO.Role("image_depicts", "claude-opus-5-5", "low", "x")
    RO.check_applied_escalations(
        (owner_move(**{"from": "claude-haiku-5-5", "to": "claude-opus-5-5"}),), roles
    )  # two tiers up: no tier rule binds an owner move


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"decision": "decision 40"}, "not an owner decision id"),
        ({"decision": ""}, "carries exactly"),
        ({"reason": " "}, "carries exactly"),
        ({"evidence": ()}, "carries exactly"),
        ({"evidence": ("",)}, "carries exactly"),
        ({"evidence": "cal-1"}, "carries exactly"),
        ({"to": "claude-sonnet-5-5"}, "to itself moves nothing"),
        ({"to": "MiniMax-M3.1-Flash-Preview"}, "not a model a role may be registered to"),
        ({"effort": "extreme"}, "effort 'extreme'"),
        ({"role": "writer"}, "unregistered role 'writer'"),
    ],
)
def test_a_thin_or_unknown_owner_move_is_refused(over: dict[str, object], message: str) -> None:
    roles = dict(RO.ROLES)
    roles["image_depicts"] = RO.Role("image_depicts", "claude-haiku-5-5", "low", "x")
    with pytest.raises(RO.RoleError, match=message):
        RO.check_applied_escalations((owner_move(**over),), roles)


def test_an_owner_move_lacking_a_key_or_carrying_an_extra_one_is_refused() -> None:
    move = owner_move()
    with pytest.raises(RO.RoleError, match="carries exactly"):
        RO.check_applied_escalations(({k: v for k, v in move.items() if k != "effort"},), RO.ROLES)
    with pytest.raises(RO.RoleError, match="carries exactly"):
        RO.check_applied_escalations(({**move, "extra": "x"},), RO.ROLES)


def test_a_registry_that_left_its_owner_move_is_refused_in_model_and_in_effort() -> None:
    moves = RO.APPLIED_ESCALATIONS
    other_model = dict(RO.ROLES)
    other_model["card_writer"] = RO.Role(
        "card_writer", "claude-sonnet-5-5", "high", "wb_cards_accepted"
    )
    with pytest.raises(RO.RoleError, match="card_writer is registered to claude-sonnet-5-5"):
        RO.check_applied_escalations(moves, other_model)
    other_effort = dict(RO.ROLES)
    other_effort["hook_rater"] = RO.Role(
        "hook_rater", "claude-opus-5-5", "xhigh", "design_run_hand_drawn_60"
    )
    with pytest.raises(RO.RoleError, match="hook_rater is registered at effort xhigh"):
        RO.check_applied_escalations(moves, other_effort)


def test_an_owner_move_that_does_not_follow_the_chain_is_refused() -> None:
    with pytest.raises(RO.RoleError, match="does not start where the last one ended"):
        RO.check_applied_escalations(
            (
                *RO.APPLIED_ESCALATIONS,
                owner_move(role="card_writer", **{"from": "claude-sonnet-5-5"}),
            ),
            RO.ROLES,
        )


def test_require_owner_move_names_what_is_missing() -> None:
    move = RO.require_owner_move(
        "field_researcher", "D36", model="claude-sonnet-5-5", calibration_id="fr-general-001"
    )
    assert move["role"] == "field_researcher" and move["decision"] == "D36"
    with pytest.raises(
        RO.RoleError, match="no applied owner move of role fact_checker names decision D37"
    ):
        RO.require_owner_move(
            "fact_checker", "D37", model="claude-sonnet-5-5", calibration_id="teaser-2026-10-09b"
        )
    with pytest.raises(RO.RoleError, match="no applied owner move of role pilot_judge"):
        RO.require_owner_move(
            "pilot_judge", "D36", model="claude-opus-5-5", calibration_id="fr-general-001"
        )
    with pytest.raises(RO.RoleError, match="registered to claude-sonnet-5-5, not claude-opus-5-5"):
        RO.require_owner_move(
            "web_verifier", "D36", model="claude-opus-5-5", calibration_id="teaser-2026-10-09c"
        )
    with pytest.raises(RO.RoleError, match="does not rest on cal-x"):
        RO.require_owner_move(
            "web_verifier", "D36", model="claude-sonnet-5-5", calibration_id="cal-x"
        )


# ---------------------------------------------------------------------- the candidate model
def test_a_candidate_is_a_registrable_model_that_is_not_the_registered_one() -> None:
    assert RO.candidate_model("web_verifier", "claude-haiku-5-5") == "claude-haiku-5-5"
    with pytest.raises(RO.RoleError, match="is the registered model of web_verifier"):
        RO.candidate_model("web_verifier", "claude-sonnet-5-5")
    with pytest.raises(RO.RoleError, match="not a model a role may be registered to"):
        RO.candidate_model("web_verifier", "MiniMax-M3.1-Flash-Preview")
    with pytest.raises(RO.RoleError, match="no role"):
        RO.candidate_model("writer", "claude-haiku-5-5")


def test_a_candidate_digest_is_the_entry_with_the_candidate_and_leaves_the_registry_alone() -> None:
    registered = RO.role_sha256("web_verifier")
    candidate = RO.role_sha256("web_verifier", model="claude-haiku-5-5")
    assert candidate != registered
    assert RO.role_sha256("web_verifier", model="claude-sonnet-5-5") == registered
    assert RO.ROLES["web_verifier"].model == "claude-sonnet-5-5"
    entry = RO.ROLES["web_verifier"]
    body = json.dumps(
        {
            "name": "web_verifier",
            "model": "claude-haiku-5-5",
            "effort": entry.effort,
            "calibration_set": entry.calibration_set,
            "threshold": None,
        },
        sort_keys=True,
    )
    assert candidate == hashlib.sha256(body.encode("utf-8")).hexdigest()


def test_a_candidate_stamp_is_the_stamp_of_the_candidate_only() -> None:
    RO.require_candidate_stamp("claude-haiku-5-5", OH.ANSWER_MODELS["claude-haiku-5-5"])
    with pytest.raises(RO.RoleError, match="candidate model is claude-haiku-5-5"):
        RO.require_candidate_stamp("claude-haiku-5-5", OH.SONNET_MODEL)


# ------------------------------------------------------------------------------- the digests
def test_a_role_digest_changes_with_any_field_of_the_role() -> None:
    base = RO.role_sha256("card_writer")
    assert base == RO.role_sha256("card_writer")
    assert base != RO.role_sha256("hook_rater")
    body = json.dumps(
        {
            "name": "card_writer",
            "model": RO.ROLES["card_writer"].model,
            "effort": RO.ROLES["card_writer"].effort,
            "calibration_set": RO.ROLES["card_writer"].calibration_set,
            "threshold": None,
        },
        sort_keys=True,
    )
    assert base == hashlib.sha256(body.encode("utf-8")).hexdigest()


def test_the_registry_file_digest_is_the_sha256_of_roles_py() -> None:
    assert (
        RO.registry_sha256() == hashlib.sha256((REMEDIATION / "roles.py").read_bytes()).hexdigest()
    )


# --------------------------------------------------------------------------------- the CLI
def _handoff_with_a_question(root: Path) -> None:
    OH.export(
        root,
        batch_id="batch-0001",
        stage="check",
        label="site-1",
        field=None,
        prompt="Is it so?\n",
    )


def _answer_argv(root: Path, text: Path, *extra: str) -> list[str]:
    return [
        sys.executable,
        str(REMEDIATION / "opus_handoff.py"),
        "answer",
        "--dir",
        str(root),
        "--batch-id",
        "batch-0001",
        "--stage",
        "check",
        "--label",
        "site-1",
        "--answered-by",
        "agent-7",
        "--text-file",
        str(text),
        *extra,
    ]


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", check=False)


def _stored(root: Path) -> dict[str, str]:
    path = root / OH.answer_relpath("batch-0001", "check", "site-1")
    return json.loads(path.read_text(encoding="utf-8"))


def test_answer_with_a_role_records_the_role_in_answered_by(tmp_path: Path) -> None:
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("VERDICT: SUPPORTED\n", encoding="utf-8")

    done = _run(
        _answer_argv(tmp_path, text, "--model", "claude-opus-5-6", "--role", "enrich_writer")
    )

    assert done.returncode == 0, done.stderr
    stored = _stored(tmp_path)
    assert stored["answered_by"] == "enrich_writer:agent-7"
    assert stored["model"] == OH.OPUS_5_6_MODEL
    assert set(stored) == OH.ANSWER_KEYS  # the frozen shape did not grow


@pytest.mark.parametrize(
    "model", ["claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5"]
)
def test_answer_with_a_role_refuses_a_model_that_is_not_the_registered_one(
    tmp_path: Path, model: str
) -> None:
    """Since D159 the registered model of every role is Opus 5.6: the recorder refuses every other
    model for a role's new answer - Opus 5.5 too, on which it answered under D157, Fable, on which
    it answered under D153, and Sonnet, on which this role answered until then."""
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("VERDICT: SUPPORTED\n", encoding="utf-8")

    refused = _run(_answer_argv(tmp_path, text, "--model", model, "--role", "enrich_writer"))

    assert refused.returncode == 2
    assert "role enrich_writer is registered to claude-opus-5-6" in refused.stderr
    assert f"not {model}" in refused.stderr
    assert not (tmp_path / OH.answer_relpath("batch-0001", "check", "site-1")).exists()


def test_answer_with_an_unknown_role_is_refused(tmp_path: Path) -> None:
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("VERDICT: SUPPORTED\n", encoding="utf-8")

    refused = _run(_answer_argv(tmp_path, text, "--model", "claude-opus-5-5", "--role", "poet"))

    assert refused.returncode == 2 and "poet" in refused.stderr


def test_answer_without_a_role_keeps_the_agent_name_as_given(tmp_path: Path) -> None:
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("VERDICT: SUPPORTED\n", encoding="utf-8")

    done = _run(_answer_argv(tmp_path, text, "--model", "claude-haiku-5-5"))

    assert done.returncode == 0, done.stderr
    assert _stored(tmp_path)["answered_by"] == "agent-7"
    assert _stored(tmp_path)["model"] == OH.HAIKU_MODEL


# ------------------------------------------------------------- the candidate trial's recorder
def test_answer_of_a_candidate_trial_records_the_role_and_the_candidates_stamp(
    tmp_path: Path,
) -> None:
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("VERDICT: SUPPORTED\n", encoding="utf-8")

    done = _run(
        _answer_argv(
            tmp_path, text, "--model", "claude-haiku-5-5", "--role", "fact_checker",
            "--candidate-model", "claude-haiku-5-5",
        )
    )  # fmt: skip

    assert done.returncode == 0, done.stderr
    stored = _stored(tmp_path)
    assert stored["answered_by"] == "fact_checker:agent-7"
    assert stored["model"] == OH.ANSWER_MODELS["claude-haiku-5-5"]
    assert set(stored) == OH.ANSWER_KEYS
    # a trial answer is not the registered role's: the registry's own stamp check says so
    assert (
        RO.answer_problem(stored["answered_by"], stored["model"], answered_at=stored["answered_at"])
        is not None
    )


def test_a_candidate_trial_answer_needs_a_role(tmp_path: Path) -> None:
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("x\n", encoding="utf-8")
    refused = _run(
        _answer_argv(
            tmp_path, text, "--model", "claude-haiku-5-5", "--candidate-model", "claude-haiku-5-5"
        )
    )
    assert refused.returncode == 2 and "name it with --role" in refused.stderr


@pytest.mark.parametrize(
    ("model", "candidate", "message"),
    [
        ("claude-opus-5-6", "claude-opus-5-6", "is the registered model of web_verifier"),
        ("claude-opus-5-5", "claude-opus-5-5", "owner decision D159 took web_verifier from"),
        ("claude-fable-5-2", "claude-fable-5-2", "owner decision D157 took web_verifier from"),
        ("claude-sonnet-5-5", "claude-sonnet-5-5", "owner decision D153 took web_verifier from"),
        ("claude-sonnet-5-5", "claude-haiku-5-5", "is not the candidate model claude-haiku-5-5"),
    ],
)
def test_a_candidate_trial_answer_names_a_candidate_that_is_not_the_registered_model(
    tmp_path: Path, model: str, candidate: str, message: str
) -> None:
    _handoff_with_a_question(tmp_path)
    text = tmp_path / "a.txt"
    text.write_text("x\n", encoding="utf-8")
    refused = _run(
        _answer_argv(
            tmp_path, text, "--model", model, "--role", "web_verifier",
            "--candidate-model", candidate,
        )
    )  # fmt: skip
    assert refused.returncode == 2 and message in refused.stderr
    assert not (tmp_path / OH.answer_relpath("batch-0001", "check", "site-1")).exists()


def test_an_owner_decision_does_not_reach_past_a_later_move_of_the_role() -> None:
    """D36 put `fact_checker` on Sonnet; the later tier move of wc-fc-1 (D51) took it to Opus, so a
    verdict made on Opus is not the model the decision kept, whatever the registry holds."""
    assert RO.ROLES["fact_checker"].model == "claude-opus-5-5"
    assert RO.last_move("fact_checker")["calibration_id"] == "wc-fc-1"
    with pytest.raises(RO.RoleError, match="ends at claude-sonnet-5-5, not claude-opus-5-5"):
        RO.require_owner_move(
            "fact_checker", "D36", model="claude-opus-5-5", calibration_id="teaser-2026-10-09b"
        )


def test_the_owner_move_of_d46_puts_the_card_writer_on_opus() -> None:
    """D46 (2026-10-19): the writer goes back to Opus after its Sonnet pilot, as the last record of
    its chain - D36 had moved it from Opus to Sonnet."""
    move = RO.owner_move("card_writer", "D46")
    assert move is not None and RO.last_move("card_writer") == move
    assert (move["from"], move["to"], move["effort"]) == (
        "claude-sonnet-5-5",
        "claude-opus-5-5",
        "high",
    )
    assert move["evidence"] == ("wb-shorts-pilot-2026-10-18",)
    assert RO.ROLES["card_writer"].model == "claude-opus-5-5"


# ------------------------------------------------------------------------- the settled tier moves
def test_the_failed_card_calibration_of_adversarial_is_settled_by_card_adversarial() -> None:
    """teaser-2026-10-10 failed the shared `adversarial` on Sonnet with a tier move to Opus. It was
    never applied: the card context moved to `card_adversarial` on Opus (D45), and the shared role
    stays on Sonnet for the fields, identity and image lanes."""
    settled = RO.settled_tier_move("adversarial", "teaser-2026-10-10")
    assert settled is not None and dict(settled) == {
        "role": "adversarial",
        "from": "claude-sonnet-5-5",
        "to": "claude-opus-5-5",
        "calibration_id": "teaser-2026-10-10",
        "reason": "failed: adversarial_agreement",
        "settled_by": "card_adversarial",
        "decision": "D45",
        "how": settled["how"],
    }
    assert "card_adversarial" in settled["how"] and "Sonnet" in settled["how"]
    assert RO.ROLES["adversarial"].model == "claude-sonnet-5-5"
    card = RO.ROLES["card_adversarial"]
    assert (card.model, card.effort) == ("claude-opus-5-5", "high")
    assert RO.last_move("card_adversarial") is None  # a new role, not a move
    assert not any(
        m["role"] == "adversarial" and m.get("calibration_id") == "teaser-2026-10-10"
        for m in RO.APPLIED_ESCALATIONS
    )
    assert RO.settled_tier_move("adversarial", "teaser-2026-10-09c") is None
    assert RO.settled_tier_move("hook_rater", "teaser-2026-10-10") is None
    RO.check_settled_tier_moves(RO.SETTLED_TIER_MOVES, RO.APPLIED_ESCALATIONS, RO.ROLES)


def settled_move(**over: object) -> dict[str, object]:
    move: dict[str, object] = {**RO.SETTLED_TIER_MOVES[0]}
    move.update(over)
    return move


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"how": " "}, "carries exactly"),
        ({"settled_by": None}, "carries exactly"),
        ({"decision": "the owner"}, "is not an owner decision id"),
        ({"settled_by": "writer"}, "unregistered role"),
        ({"role": "writer"}, "unregistered role"),
        ({"from": "claude-haiku-5-5"}, "not one tier up"),
        ({"settled_by": "adversarial"}, "not another role that stood at claude-opus-5-5"),
        ({"settled_by": "code_builder"}, "not another role that stood at claude-opus-5-5"),
    ],
)
def test_a_thin_or_unjoined_settlement_is_refused(over: dict[str, object], message: str) -> None:
    with pytest.raises(RO.RoleError, match=message):
        RO.check_settled_tier_moves((settled_move(**over),), RO.APPLIED_ESCALATIONS, RO.ROLES)


def test_a_settlement_with_a_key_too_many_or_too_few_is_refused() -> None:
    with pytest.raises(RO.RoleError, match="carries exactly"):
        RO.check_settled_tier_moves(
            ({**settled_move(), "extra": "x"},), RO.APPLIED_ESCALATIONS, RO.ROLES
        )
    short = {k: v for k, v in settled_move().items() if k != "how"}
    with pytest.raises(RO.RoleError, match="carries exactly"):
        RO.check_settled_tier_moves((short,), RO.APPLIED_ESCALATIONS, RO.ROLES)


def test_a_role_that_moved_has_an_applied_move_not_a_settled_one() -> None:
    """The settled role stays where the move started: a registry that moved it is refused, and so
    is a move that is applied and settled at once."""
    moved = dict(RO.ROLES)
    moved["adversarial"] = RO.Role("adversarial", "claude-opus-5-5", "high", "opus_audit_934")
    with pytest.raises(RO.RoleError, match="adversarial stood at claude-opus-5-5"):
        RO.check_settled_tier_moves(RO.SETTLED_TIER_MOVES, RO.APPLIED_ESCALATIONS, moved)
    applied = {k: settled_move()[k] for k in ("role", "from", "to", "calibration_id", "reason")}
    with pytest.raises(RO.RoleError, match="applied and settled at once"):
        RO.check_settled_tier_moves(
            RO.SETTLED_TIER_MOVES, (*RO.APPLIED_ESCALATIONS, applied), RO.ROLES
        )
