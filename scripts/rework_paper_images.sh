#!/usr/bin/env bash
# Re-embed images for every public research paper, newest first, and stop
# before the MiniMax budget runs dry.
#
# WHY TWO QUOTA GATES
# The weekly budget is what Theo's Friday batch window competes for; the
# 5-hour window is what stops a backfill mid-paper. On 2026-08-31 the weekly
# still read 52% while the 5h window sat at 0% and the limiter froze in place
# with a six-hour wait cap, so the run slept instead of working. Both are
# checked before each paper, neither during one — abandoning a half-embedded
# paper wastes what it already spent.
#
# The 5h window is a FIXED BLOCK, not a sliding one: the probe's
# `five_hour_end_time` lands on 00:00/05:00/10:00... UTC, so an exhausted
# window stays at 0% until its block ends, however long ago the spending
# stopped. Waiting is still right, but expect it to sit at 0% for the rest of
# the block rather than creeping back up.
#
# BOTH READINGS LAG. The weekly figure can understate what a run has
# actually cost: four papers read as -6% live on 2026-08-31 and had settled
# to -16% by the next morning, with no container having called the API in
# between. MIN_WEEKLY therefore needs far more headroom than the arithmetic
# suggests — the number it is comparing is stale by hours.
#
# WHY IT IS NOT SAFE TO PUSH WHILE THIS RUNS
# The deploy skips rebuilding ancient_nerds_theo_worker only while a row in
# research_requests is 'running'. A backfill creates no such row, so the
# worker counts as idle, gets rebuilt, and takes this `docker exec` with it.
# If a deploy starts by accident, `gh run cancel <id>` still saves the run as
# long as the VPS HEAD has not moved yet.
#
# Usage (on the VPS, detached so an ssh drop can't kill it):
#   cd /var/www/ancientnerds
#   setsid nohup bash scripts/rework_paper_images.sh > /tmp/rework.log 2>&1 &
#   tail -f /tmp/rework_progress.log
#
# Re-running is safe and resumes where the budget stopped it: papers already
# reworked are simply done again, so pass SKIP_SLUGS to leave them alone.
set -euo pipefail

# Reserve for Theo: THEO_RUN_COST_PCT says one research-only run costs ~9% of
# the weekly budget (the M3 paper run it replaced cost ~25%, which set this
# floor), and the batch window opens Friday. 45 leaves room for the billing lag above —
# at 35 the settled figure could already be under Theo's reserve by the time
# the backfill notices.
MIN_WEEKLY=${MIN_WEEKLY:-45}
# Below this the limiter starts freezing between calls; a paper begun here
# would sleep more than it works. Waited out rather than stopped on.
MIN_5H=${MIN_5H:-25}
WAIT_STEP_S=${WAIT_STEP_S:-900}
MAX_WAIT_5H_S=${MAX_WAIT_5H_S:-28800}   # 8h — well past a full 5h window
SKIP_SLUGS="${SKIP_SLUGS:-}"
PROGRESS=${PROGRESS:-/tmp/rework_progress.log}
percent='([0-9]{1,2}|100)'
quota_format="^$percent $percent$"
# The backfill exits 1 for a damaged stored paper and for a crash, and those end
# the run. It exits 1 as well for a sound paper that keeps the images it has: no
# safe candidate, a curated text, or a paper only theo_publish may change. The
# log tells them apart, and the run goes on with the next paper.
no_new_image='Left without new images: 1$|JournalledPaperError: '
: > "$PROGRESS"

# ONE probe, both numbers, echoed as "<weekly> <5h>". Two forced probes
# back to back is a wasted API round-trip on a budget we are trying to save.
#
# `or -1` would be wrong here: a genuine 0% is falsy, so an exhausted window
# would report as an unreadable probe. `is None` is the only correct test.
quota() {
    docker exec ancient_nerds_theo_worker python -c "
from pipeline.lyra.minimax_shared import probe_minimax_quota
p = probe_minimax_quota(force=True)
w, h = p.get('weekly_remaining_percent'), p.get('five_hour_remaining_percent')
print(int(w) if w is not None else -1, int(h) if h is not None else -1)
" 2>/dev/null | tail -1
}

if ! slugs=$(docker exec ancient_nerds_db psql -U ancient_map -d ancient_map -tAc \
    "SELECT slug FROM research_requests
     WHERE is_public AND status='completed' AND slug IS NOT NULL
     ORDER BY published_at DESC" | tr -d '\r'); then
    echo "[$(date -Is)] FAILED to list papers" >> "$PROGRESS"
    exit 1
fi

while IFS= read -r slug; do
    [ -n "$slug" ] || continue
    case " $SKIP_SLUGS " in *" $slug "*) continue;; esac

    # Each probe must satisfy both gates, including the first after a wait.
    waited=0
    while true; do
        if ! reading=$(quota) || [[ ! "$reading" =~ $quota_format ]]; then
            echo "[$(date -Is)] FAILED: unreadable quota for $slug" >> "$PROGRESS"
            exit 1
        fi
        read -r w h <<< "$reading"
        echo "[$(date -Is)] weekly=${w}% 5h=${h}% next=$slug" >> "$PROGRESS"
        if [ "$w" -lt "$MIN_WEEKLY" ]; then
            echo "[$(date -Is)] STOP: weekly ${w}% below the Theo reserve ${MIN_WEEKLY}%" >> "$PROGRESS"
            break 2
        fi
        if [ "$h" -ge "$MIN_5H" ]; then
            break
        fi
        if [ "$waited" -ge "$MAX_WAIT_5H_S" ]; then
            echo "[$(date -Is)] STOP: 5h window still ${h}% after $((waited / 3600))h" >> "$PROGRESS"
            break 2
        fi
        echo "[$(date -Is)] 5h window ${h}% — waiting ${WAIT_STEP_S}s for it to refill" >> "$PROGRESS"
        sleep "$WAIT_STEP_S"
        waited=$((waited + WAIT_STEP_S))
    done

    log="/tmp/rework_${slug:0:40}.log"
    rc=0
    docker exec ancient_nerds_theo_worker python -m pipeline.lyra.backfill_probative_images \
        --slug "$slug" --replace --apply > "$log" 2>&1 || rc=$?
    result=$(sed -nE '/Images added|no images embedded|diverges from report|journalled paper/Ip' "$log" | tail -2 | tr '\n' ' ')
    if [ "$rc" -eq 0 ]; then
        state=DONE
    elif [ "$rc" -eq 1 ] && grep -qE "$no_new_image" "$log"; then
        state=UNCHANGED
    else
        echo "[$(date -Is)] FAILED $slug (exit $rc) :: see $log" >> "$PROGRESS"
        exit "$rc"
    fi
    echo "[$(date -Is)] $state $slug :: ${result:-see $log}" >> "$PROGRESS"
done <<< "$slugs"
echo "[$(date -Is)] RUN COMPLETE" >> "$PROGRESS"
