# The variables and helpers of PLAYBOOK.md. Shell state does not persist: source it in EVERY call.
#   . /c/PythonProjects/AncientMap/output/remediation/final-2026-12-21/drivers/texts/env.sh; R=<run name>
cd "${REPO:-/c/PythonProjects/AncientMap}" || return 1
PY="/c/PythonProjects/AncientMap/.venv/Scripts/python.exe -X utf8"
M=output/remediation
RUNS=$M/wc_runner/runs
H=$M/handoff
L=$M/logs/p4wc
D=$M/final-2026-12-21/drivers/texts
C="$PY scripts/remediation/wc/cli.py"
OH="$PY scripts/remediation/opus_handoff.py"
SR="$PY scripts/remediation/site_review/run.py"
REV=$M/final-2026-12-21/review          # the site review: its REVIEW.jsonl says which text a finding is about
G="$PY $M/tools/write_gate4.py --group WC"
V="$PY $M/tools/verify_writes4.py --lane p4wc --allow-stamp wb-teaser-prov-% --allow-stamp wb-card-exact-s%"
ST="$PY $M/final-2026-10-08/drivers/lane-e-enrichment/tools/lane_state.py"
SLOT="$PY scripts/remediation/write_slot.py --owner texts --wait 3600"   # every --rehearse and --apply goes through it
mkdir -p "$L" "$D/briefs" "$D/logs"

# next_ordinal: the first free number of a plan batch (over every built plan and the apply root).
next_ordinal() { $ST | $PY -c "import json,sys; t=sys.stdin.read(); print(json.loads(t[t.index('{'):])['chain_info']['next_free_ordinal'])"; }

# briefs <run> <handoff suffix> <brief|verify-brief|judge-brief>: one file per batch of that round.
briefs() {
  local run=$1 round=$2 cmd=$3 out=$D/briefs/$1-$2 b
  mkdir -p "$out"
  for b in $(ls "$H/$run-$round" | grep -E '^(wn|rv|wc|verify|verify2|judge)-[0-9]{4}$'); do
    $C "$cmd" --run-dir "$RUNS/$run" --handoff "$H/$run-$round" --batch-id "$b" 2>"$out.err" |
      grep -v '^WC_EXIT=' >"$out/$b.txt" || { tail -2 "$out.err" >&2; return 1; }
  done
  ls "$out" | wc -l
}

# leftover <site list> <run> ...: the listed sites none of the runs' plans writes.
leftover() {
  $PY - "$RUNS" "$@" <<'PY'
import json, sys
from pathlib import Path
runs, listing, *names = sys.argv[1:]
planned = set()
for name in names:
    for line in (Path(runs) / name / "WC4.jsonl").read_text(encoding="utf-8").splitlines():
        planned |= {o["site_id"] for o in json.loads(line)["outcomes"]}
print("\n".join(s for s in Path(listing).read_text(encoding="utf-8").split() if s not in planned))
PY
}
# runs of 2026-12-22: C flow R=wcl-2026-12-22, B flow R=wn-2026-12-22-b1, A flow R=wn-2026-12-22-a1
