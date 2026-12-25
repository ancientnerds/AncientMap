"""Nether Heyford Roman Villa: its three pictures show the pavement of another villa and leave the page. (2026-12-25)

    $PY …/drivers/images/other_villa.py       # served_image/gallery-2026-12-25-heyford/chunks/chunk-001; then write_gallery.sh

The page is the villa at Whitehall Farm, found in 1996 (county record MNN115506); the three engravings show the mosaic found in 1699 in
Horestone Meadow, the villa of record MNN8589, 1.8 km east. A page reader found it and a second one confirmed it against the county record.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from gallery_audit import chunk_writer as CW  # noqa: E402

SID, RULE = "bb0df218-2b05-41e7-b496-73c458bae35f", "picture-of-another-site"
ROWS = {
    "93628": "Roman Pavement Discover'd Ann. 1699 in Horsestone Medow",
    "93629": "Roman Pavement Found at Nether-Heyford: the ruins of the Roman villa at Horestone / Horsestone meadow",
    "93626": "Northamptonshire 024: Fig 24. Mosaic Found at Nether Heyford in 1699 (Morton, p. xiv)",
}
PROOF = [
    {"source": "https://her.northamptonshire.gov.uk/Monument/MNN8589", "quote": "Site of a Roman villa found in 1699 at Nether Heyford in Horestone or Horsestone meadow. The principal discovery was part of a polychrome mosaic with an elaborate geometrical design."},
    {"source": "read by a page reader and confirmed by a second reader", "answered_by": "changed-pages-check", "model": "claude-opus-5-6"},
]
HERO = "/data/images/wiki/bb0df218/Roman Pavement Discover'd Ann. 1699 in Horsestone Medow.webp"


def main() -> int:
    changes = [CW.Change("wiki_images", "is_excluded", row, SID, "false", "true", RULE, f"row {row} ({title}) shows the villa in Horestone Meadow", PROOF) for row, title in ROWS.items()]
    changes += [
        CW.Change("wiki_images", "is_hero", "93628", SID, "true", "false", RULE, "row 93628 was the main picture", PROOF),
        CW.Change("unified_sites", "thumbnail_url", SID, SID, HERO, None, RULE, "the main picture shows another villa and no other picture is on record", PROOF),
    ]
    lane = CW.Lane("served-image", "WD2/gallery-check", "served-image-2026-12-25-heyford", "authoritative", "gallery check")
    CW.emit_chunks(ROOT / "output/remediation/served_image/gallery-2026-12-25-heyford/chunks", CW.chunk_changes(lane, changes, may_empty=frozenset({SID})))
    print(len(changes), "rows planned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
