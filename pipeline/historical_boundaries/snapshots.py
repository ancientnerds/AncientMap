# SPDX-License-Identifier: AGPL-3.0-only
"""Historical snapshots shared by the timeline exporter and card tagger."""

import json
from pathlib import Path

from shapely.geometry import shape

HISTORICAL_DIR = Path("public/data/historical")


def load_empire_catalog(root: Path) -> dict[str, dict]:
    """Keep the tagger's directory order and check every empire listed by the timeline."""
    empires = {}
    for directory in root.iterdir():
        if not directory.is_dir():
            continue
        path = directory / "metadata.json"
        with path.open(encoding="utf-8") as file:
            meta = json.load(file)
        if meta["id"] != directory.name or not meta["years"]:
            raise ValueError(f"Invalid historical snapshot metadata in {path}")
        empires[meta["id"]] = meta

    # On a first export the per-empire files precede the combined index.
    index = root / "metadata.json"
    if index.exists():
        with index.open(encoding="utf-8") as file:
            regions = json.load(file)["empires"]
        missing = {item["id"] for region in regions.values() for item in region} - empires.keys()
        if missing:
            raise FileNotFoundError(f"Missing empire directories in {root}: {sorted(missing)}")
    if not empires:
        raise ValueError(f"No historical boundaries in {root}")
    return empires


def boundary_shape(geometry: dict | None):
    """A missing or empty boundary has neither a centroid nor a containment result."""
    if not geometry:
        raise ValueError("Missing historical boundary geometry")
    polygon = shape(geometry)
    if polygon.is_empty:
        raise ValueError("Empty historical boundary geometry")
    return polygon
