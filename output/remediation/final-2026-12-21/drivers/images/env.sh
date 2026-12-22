cd /c/PythonProjects/AncientMap || exit 1
PY="./.venv/Scripts/python.exe -X utf8"
R=scripts/remediation
RUN=$R/image_roles/run.py;  D59=$R/image_roles/d59.py;  OH=$R/opus_handoff.py
SI=$R/served_image/run.py;  JR=$R/candidate_search/judge_run.py
IH=$R/import_hero/run.py;   IW=$R/import_hero/insert_writer.py;  CW=$R/gallery_audit/chunk_writer.py
DRV=output/remediation/final-2026-12-21/drivers/images
REVIEW=output/remediation/final-2026-12-21/review
LEDGER=output/remediation/final-2026-12-21/LEDGER.jsonl
WIKI=output/remediation/final-2026-10-08/wiki_cache
IMPORT=data/raw/ancient_nerds/ancient_nerds_original.geojson
OLD=output/remediation/candidate_search/candidates-2026-10-06
S0930=output/remediation/served_image/served-image-2026-09-30
OFFSITE=C:/PythonProjects/AncientMap-Offsite/images/wiki
OFFSITE_SH=/c/PythonProjects/AncientMap-Offsite/images/wiki
VPSWIKI=/var/www/ancientnerds/public/data/images/wiki
psqlf() { ssh -o ConnectTimeout=20 ancientnerds "docker exec -i ancient_nerds_db psql -U ancient_map -d ancient_map -At -F '|'" < "$1"; }
batches() { $PY -I -c "import json,sys; print('\n'.join(json.load(open(sys.argv[1],encoding='utf-8'))['batches']))" "$1"; }
refresh() { SH=$(cut -c1-8 "$1" | sort -u | tr '\n' ' '); ssh ancientnerds "tar -C $VPSWIKI -cf - $SH" | tar -C "$OFFSITE_SH" --skip-old-files -xf -; echo "exit ${PIPESTATUS[0]} ${PIPESTATUS[1]}"; }
# part A, run review1 (2026-12-22)
S=output/remediation/served_image/served-image-2026-12-22-review1
HS=output/remediation/handoff/served-image-2026-12-22-review1
# part B (credits), run of 2026-12-22
C59=output/remediation/candidate_search/candidates-2026-12-22-d59
H59=output/remediation/handoff/images-d59-2026-12-22
I59=output/remediation/import_hero/insert-2026-12-22-d59
# part C: `stage 01` sets C, H, I and T of that stage
stage() { K=$1; C=output/remediation/candidate_search/d17-2026-12-22-s$K; H=output/remediation/handoff/images-d17-2026-12-22-s$K; I=output/remediation/import_hero/insert-2026-12-22-s$K; T=$DRV/stage-$K; mkdir -p $T $DRV/sql; }
