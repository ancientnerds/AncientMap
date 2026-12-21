"""Synthetic production rows for the identity discovery tests (the shape `export.py` reads)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
for _root in (str(REPO), str(REPO / "scripts" / "remediation")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from identity import entities, export  # noqa: E402

_COUNTER = {"n": 0}

#: The roles the identity stages' answers come from (`identity.dup_judge`, `parent_judge`).
CALIBRATED_ROLES = ("web_verifier", "adversarial", "pilot_judge")
#: The calibration id `passed_calibrations` gives each of them.
CALIBRATED = {role: f"cal-{role}" for role in CALIBRATED_ROLES}


def passed_calibrations(root: Path, roles: tuple[str, ...] = CALIBRATED_ROLES) -> dict[str, str]:
    """A sealed, passed calibration per role under `root` (`calibrate_claude`'s files), as
    `{role: calibration id}`: what an import must be given for the roles that answered."""
    import roles as RO

    ids = {role: CALIBRATED[role] for role in roles}
    (root / "verdicts").mkdir(parents=True, exist_ok=True)
    seals = {
        cid: {"calibration_id": cid, "role": role, "role_sha256": RO.role_sha256(role)}
        for role, cid in ids.items()
    }
    (root / "THRESHOLDS.json").write_text(json.dumps(seals), encoding="utf-8")
    for role, cid in ids.items():
        (root / "verdicts" / f"{cid}.json").write_text(
            json.dumps({"calibration_id": cid, "role": role, "passed": True}), encoding="utf-8"
        )
    return ids


def site(**over: Any) -> dict[str, Any]:
    """One `shown` row; every key `export.SHOWN_SQL` selects, with an unremarkable default."""
    _COUNTER["n"] += 1
    n = _COUNTER["n"]
    row: dict[str, Any] = {
        "id": f"00000000-0000-4000-8000-{n:012d}",
        "name": f"Site {n}",
        "country": "Greece",
        "site_type": "Temple",
        "lat": 38.0,
        "lon": 23.0,
        "period_start": -500,
        "period_end": None,
        "period_name": "500 BC",
        "source_url": None,
        "scope_status": None,
        "scope_reason": None,
        "created_at": f"2026-03-04 21:07:{n % 60:02d}",
        "parent_site_id": None,
        "description": "A ruined temple.",
        "description_chars": 16,
        "description_lane": "L",
        "images": 1,
        "images_all": 1,
        "links": 0,
        "names_rows": 1,
        "has_card": False,
        "outside_window": False,
        "label_borderline": False,
        "label_open_question": False,
    }
    row.update(over)
    row.setdefault("description_full", row["description"])
    return row


def ext(site_id: str, kind: str, value: str) -> dict[str, str]:
    return {"site_id": site_id, "kind": kind, "value": value}


def export_of(
    shown: list[dict[str, Any]],
    *,
    ext_ids: list[dict[str, Any]] | None = None,
    names: list[dict[str, Any]] | None = None,
    pairs: list[dict[str, Any]] | None = None,
    losers: list[dict[str, Any]] | None = None,
    period_journal: list[dict[str, Any]] | None = None,
) -> export.Export:
    return export.Export(
        shown=shown,
        ext_ids=ext_ids or [],
        names=names or [],
        pairs=pairs or [],
        losers=losers or [],
        period_journal=period_journal or [],
        exported_at="2026-10-08 20:00:00+00",
    )


def entity(qid: str, *, p31: tuple[str, ...] = (), label: str | None = None, aliases=()) -> dict:
    """A raw `wbgetentities` entity with the parts the discovery reads."""
    return {
        "id": qid,
        "labels": {"en": {"language": "en", "value": label}} if label else {},
        "aliases": {"en": [{"language": "en", "value": a} for a in aliases]},
        "claims": {
            "P31": [
                {
                    "mainsnak": {
                        "snaktype": "value",
                        "datavalue": {"type": "wikibase-entityid", "value": {"id": c}},
                    },
                    "rank": "normal",
                }
                for c in p31
            ]
        },
    }


def store_of(
    tmp_path: Path,
    items: dict[str, dict[str, Any]],
    classes: dict[str, str],
    *,
    delta: dict[str, dict[str, Any]] | None = None,
) -> entities.EntityStore:
    """An `EntityStore` over throwaway harvest and delta roots."""
    harvest_root, delta_root = tmp_path / "harvest", tmp_path / "delta"
    for root, group in ((harvest_root, items), (delta_root, delta or {})):
        (root / "entities").mkdir(parents=True, exist_ok=True)
        for qid, item in group.items():
            (root / "entities" / f"{qid}.json").write_text(json.dumps(item), encoding="utf-8")
    (harvest_root / "CLASSES.json").write_text(
        json.dumps({q: {"label": label, "p279": []} for q, label in classes.items()}),
        encoding="utf-8",
    )
    return entities.EntityStore(harvest_root, delta_root)
