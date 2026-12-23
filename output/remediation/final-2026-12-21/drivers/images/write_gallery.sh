# write_gallery.sh RUN_DIR CHUNK : the pictures of gallery_check.py that leave a gallery; stops when unclean
cd /c/PythonProjects/AncientMap; . output/remediation/final-2026-12-21/drivers/images/env.sh; K=$1/chunks/$2; N=$(basename $1)
G=$DRV/logs/$N; mkdir -p $G; ST=$($PY -c "import json,sys;print(json.load(open(sys.argv[1],encoding='utf-8'))['stamp'])" $K/CHUNK.json)
for s in check rehearse apply readback rehearse-rollback; do
  $PY scripts/remediation/write_slot.py --owner images --wait 3600 --stamp "$ST" -- $PY $CW $K --$s > $G/$2-$s.log 2>&1; rc=$?
  echo "$s rc $rc | $(grep -v INFO $G/$2-$s.log | tail -n 1 | cut -c1-200)"; [ $rc = 0 ] || exit 1
done
echo "GALLERY DONE $N $2 $ST"
