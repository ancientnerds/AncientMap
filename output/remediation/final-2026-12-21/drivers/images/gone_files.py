"""Pictures whose file Wikimedia Commons deleted for its rights: they leave the galleries, and a main picture among them is replaced or cleared. (2026-12-24)

    $PY …/drivers/images/gone_files.py       # served_image/gallery-2026-12-24-gone/chunks/chunk-001; then write_gallery.sh

Found by asking Commons for all 38,064 shown files (six titles missing, one of them a "?" cut from its name); the deletion log was read by the
orchestrator and by a second agent, who also looked at both new main pictures. A new first picture for the Lion Tombs comes by the INSERT lane.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path("C:/PythonProjects/AncientMap")
sys.path[:0] = [str(ROOT / "scripts/remediation"), str(ROOT)]
from gallery_audit import chunk_writer as CW  # noqa: E402

GAM, DED = "3e60d066-60c4-41a5-a114-26569645efce", "9a9a0dca-52c8-44c2-94f6-adb655db17dd"
GONE = [
    ("69744", GAM, "Rock art in Ordubad.jpg", "2026-11-11", "No permission since 3 November 2026"),
    ("87351", DED, "Dedan tomb 1.jpg", "2026-09-06", "Copyright violation: saudiarabiatourismguide.com (September 19, 2017). Credited as (photo: F. Egal)"),
    ("102091", "e2f8cf43-f499-4363-8fcb-af93e79ea756", "Reconstruction of ancient Corinthos.jpg", "2026-10-30", "per Commons:Deletion requests/File:Reconstruction of ancient Corinthos.jpg"),
    ("91872", "b1b150e6-ebca-4c21-ad56-ddccd8c9afcc", "Tafel Kabiren.jpg", "2026-12-23", "per Commons:Deletion requests/File:Tafel Kabiren.jpg"),
    ("84411", "89c1b8db-9d47-4183-b46f-e43bf3d90ecf", "Qaraköpək təpə yaşayış yerində arxeoloji qazıntılar, 1968-ci il.jpg", "2026-12-08", "No permission since 30 November 2026"),
]
NEW = [
    {"source": "https://commons.wikimedia.org/wiki/File:Gəmiqaya_rəsmləri_(2).jpg", "quote": "Category:Gamigaya Petroglyphs", "license": "CC BY-SA 4.0", "author": "Rəcəb Həsənbəyov"},
    {"source": "looked at by the orchestrator", "answered_by": "orchestrator", "model": "claude-opus-5-6", "shows": "the same boulder and carvings as the deleted file, sharper"},
    {"source": "looked at by a second agent", "answered_by": "picture-second-check", "model": "claude-opus-5-6", "shows": "the same boulder and carvings as the deleted Rock_art_in_Ordubad picture: concentric rings, two human figures, a horned animal"},
]


def main() -> int:
    changes, proof = [], {}
    for row, sid, name, day, said in GONE:
        proof[row] = [{"source": "https://commons.wikimedia.org/w/api.php?action=query&list=logevents", "file": name, "deleted": day, "quote": said}, {"source": "the same log read by a second agent", "answered_by": "picture-second-check", "model": "claude-opus-5-6"}]
        changes.append(CW.Change("wiki_images", "is_excluded", row, sid, "false", "true", "commons-deleted-the-file", f"row {row}: Commons deleted {name} on {day}", proof[row]))
    changes += [
        CW.Change("wiki_images", "is_hero", "69744", GAM, "true", "false", "commons-deleted-the-file", "row 69744 was the main picture", proof["69744"]),
        CW.Change("wiki_images", "is_hero", "69741", GAM, "false", "true", "commons-deleted-the-file", "row 69741 is the new main picture", NEW),
        CW.Change("unified_sites", "thumbnail_url", GAM, GAM, "/data/images/wiki/3e60d066/Rock_art_in_Ordubad.webp", "/data/images/wiki/3e60d066/Gəmiqaya rəsmləri (2).webp", "commons-deleted-the-file", "the new main picture", NEW),
        CW.Change("wiki_images", "is_hero", "87351", DED, "true", "false", "commons-deleted-the-file", "row 87351 was the main picture", proof["87351"]),
        CW.Change("unified_sites", "thumbnail_url", DED, DED, "/data/images/wiki/9a9a0dca/Dedan_tomb_1.webp", None, "commons-deleted-the-file", "the file is gone from Commons and from the server (404)", proof["87351"]),
    ]
    lane = CW.Lane("served-image", "WD2/gallery-check", "served-image-2026-12-24-gone-files", "authoritative", "gallery check")
    chunks = CW.chunk_changes(lane, changes, may_empty=frozenset({DED}))
    CW.emit_chunks(ROOT / "output/remediation/served_image/gallery-2026-12-24-gone/chunks", chunks)
    print(len(changes), "rows planned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
