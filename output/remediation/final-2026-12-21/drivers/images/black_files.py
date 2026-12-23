"""Pictures whose served file shows nothing: transparent drawings the importer filled with black. (2026-12-23)

    $PY …/drivers/images/black_files.py       # served_image/gallery-2026-12-23-black/chunks/chunk-001; then write_gallery.sh

Found by the gallery readers and by reading all 40,151 shown files (extrema of every file); the orchestrator looked at each of the seven.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from gallery_audit import chunk_writer as CW  # noqa: E402

OFFSITE = Path("C:/PythonProjects/AncientMap-Offsite/images/wiki")
BLACK = "the served file is black: a transparent drawing was filled with black at import"
ROWS = [
    ("75967", "5d8ab96d-45d0-47dd-8e05-8202baf131c1", "Carrowmore_Megalithic_Cemetery_Map_by_W._G._Wood-Martin_1886.webp", BLACK),
    ("78068", "68181f11-04ab-4bfb-aedb-0c7bc0ebb2f8", "Carrowmore Megalithic Cemetery P51 Drawing by William Frederick Wakeman 1886.webp", BLACK),
    ("59665", "08088896-dddb-43de-a2d3-188c2cf4f61a", "hero.webp", BLACK),
    ("59656", "08088896-dddb-43de-a2d3-188c2cf4f61a", "Bølareinen riss.webp", BLACK),
    ("71531", "469a11d9-f643-4a16-a4d5-bd02ffa78850", "Plan_of_house_of_Sallustius_in_Mau_fig134.webp", BLACK),
    ("98699", "d1fb1d89-fc92-428f-9156-0b462f50569f", "Figura del complejo arqueologico del Gran Pajaten.webp", BLACK + ", only specks of the drawing are left"),
    ("83557", "85afeb46-025d-4325-a4df-b8a45a2fe008", "Plan orpington.webp", BLACK + ", its labels cannot be read"),
]


def main() -> int:
    changes = []
    for row, sid, name, why in ROWS:
        im = Image.open(OFFSITE / sid[:8] / name).convert("L")
        im.thumbnail((200, 200))
        dark = sum(im.histogram()[:25]) / (im.width * im.height)
        if dark < 0.8:
            raise SystemExit(f"{name}: only {dark:.0%} of the file is black")
        proof = [{"source": "the served file", "file": name, "black_share": round(dark, 3)}, {"source": "looked at by the orchestrator", "answered_by": "orchestrator", "model": "claude-opus-5-6", "shows": why}]
        changes.append(CW.Change("wiki_images", "is_excluded", row, sid, "false", "true", "gallery-file-shows-nothing", f"row {row}: {why}", proof))
    lane = CW.Lane("served-image", "WD2/gallery-check", "served-image-2026-12-23-black-gallery", "authoritative", "gallery check")
    CW.emit_chunks(ROOT / "output/remediation/served_image/gallery-2026-12-23-black/chunks", CW.chunk_changes(lane, changes))
    print(len(changes), "rows planned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
