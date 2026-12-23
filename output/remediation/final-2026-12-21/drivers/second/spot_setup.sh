# spot_setup.sh DIR [BATCH]: a spot check (or a trial of one) over the sites of DIR/SITES.txt: reads the live pages, builds the
# site review's packets and picture sheets, and writes one brief per batch into handoff/briefs-2026-12-23/<name>-bNN.txt.
# The answers: DIR/handoff-1 (the record) and DIR/web/r1-bNNNN.jsonl (the points settled on web pages; goal rule 4).
cd /c/PythonProjects/AncientMap || exit 1; S=$1; N=${2:-10}; name=$(basename "$S"); PY="./.venv/Scripts/python.exe -X utf8"
SR=scripts/remediation/site_review/run.py; B=output/remediation/handoff/briefs-2026-12-23; mkdir -p "$S/web"
HV=$(ls -d output/remediation/fields/wd5s/harvest-* | sort | tail -1)
say() { "$@" </dev/null 2>&1 | grep -v INFO | tail -4 | cut -c1-600; }
say $PY $SR snapshot --run "$S"; say $PY $SR export --run "$S" --handoff "$S/handoff-1" --sites "$S/SITES.txt" --batch-size "$N" --harvest "$HV"; say $PY $SR pictures --run "$S"
i=0
for b in $(ls "$S/handoff-1" | grep -E '^r1-b[0-9]{4}$'); do i=$((i + 1)); k=$(printf %02d $i)
  { $PY $SR brief --run "$S" --handoff "$S/handoff-1" --batch-id "$b" </dev/null 2>/dev/null | grep -v INFO; cat <<E

AFTER THE RECORD: this is a spot check of a finished repair, so doubts are settled on web pages and not left open.
Take every status that is not ok and every "needs_web" claim you noted, and check it on live pages; besides these, check in every text and card the
two or three claims most likely to be wrong (numbers, dates, superlatives, who found it, the point, the picture's place). Read pages with
  ./.venv/Scripts/python.exe -X utf8 scripts/remediation/web_store.py read --url "URL" --find "words"    (chain several in one Bash call; the articles of other languages, registers, museums)
or WebFetch, at most 40 pages for the whole batch; WebSearch only if it answers, never a search page of a site. Never cite ancientnerds.com. Then write one
JSON object a line into C:/PythonProjects/AncientMap/$S/web/$b.jsonl, one line per checked point, with one script:
{"site_id": "...", "aspect": "name|site_type|period|location|source_url|description|card|picture|identity|scope", "claim": "<the words or value of the page>",
 "result": "error"|"unclear"|"ok", "url": "<page>", "quote": "<its words, verbatim>", "detail": "<one sentence: what is right instead>"}
How to count, strictly and fairly:
- error: a reliable page, quoted, shows that the value or claim is false, or the point, the picture or the name is that of another place.
- unclear: two sources of the same weight disagree and our page gives one side as settled, or the source our page names does not carry the claim.
- ok: a page bears it out. A claim you merely could not find a second time is no finding: write it with result "ok" and the detail "not found again".
- A point within about 1 km, or anywhere on or in a long or large site; a year inside the band the page shows; a picture of a real part of the site: ok.
- A picture of a find from this very site (also where a museum keeps it), or a plan, drawing, lidar image or reconstruction of this very site counts as its picture (rule of the map, owner decision D116): ok.
- The page shows time as a band (before 4500 BC, 4500-3000, 3000-1500, 1500-500, 500 BC-AD 1, AD 1-500, 500-1000, 1000-1500). Where the sources give only
  an epoch word (Neolithic, Bronze Age, Iron Age, Hellenistic, Roman), the band of that epoch's beginning in the region is right, and so is a neighbouring
  band when the epoch's beginning lies near its edge.
- What a text leaves out is no error. Style and length are not judged.
Work on this file and the pages only; never grep or find over output/remediation, and read no ledger, journal or report of the campaign.
E
  } > "$B/$name-b$k.txt"
done
echo "SPOT READY $name: $i briefs, $(wc -l < "$S/SITES.txt") sites, $(ls "$B" | grep -c "^$name-b") files"
