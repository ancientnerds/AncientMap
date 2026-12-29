# SPDX-License-Identifier: AGPL-3.0-only
"""The Wikidata backfill proposes a type by the rule the site identifier uses."""

from types import SimpleNamespace

import pytest

from scripts import backfill_parent_sites as backfill


@pytest.mark.parametrize(
    ("labels", "proposed"),
    [
        (["temple"], "Temple"),
        (["archaeological site", "temple"], "Temple"),
        (["human settlement", "castle"], "Castle"),
        (["human settlement"], None),
        ([None, "cave"], "Cave"),
        ([None], None),
    ],
)
def test_the_proposed_type_is_the_most_specific_canonical_one(labels, proposed, capsys):
    qids = [f"Q{n}" for n in range(1, len(labels) + 1)]
    row = SimpleNamespace(id="s", name="Ur", period_start=None, period_name=None, site_type=None)
    fixes = backfill._run_metadata_validation(
        None,
        [row],
        {"s": "Q99"},
        {"Q99": {"instance_of": qids}},
        {qid: label for qid, label in zip(qids, labels, strict=True) if label},
        apply=False,
    )
    assert fixes == ([("s", "site_type", None, proposed, "Ur")] if proposed else [])


def test_a_type_that_is_already_right_is_not_proposed(capsys):
    row = SimpleNamespace(id="s", name="Ur", period_start=1, period_name="x", site_type="Temple")
    claims = {"Q99": {"instance_of": ["Q1"]}}
    assert not backfill._run_metadata_validation(
        None, [row], {"s": "Q99"}, claims, {"Q1": "temple"}, apply=False
    )
