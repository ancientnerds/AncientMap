# State of the goal of 2026-12-21 (resume point)

Newest entry first. Rules: `GOAL_2026-12-21.md`. Times are UTC.

## Now (2026-12-21 22:35)

- D159 is committed (36f3969, suite 12,575 passed, 0 failed). CLAUDE.md names Opus 5.6.
- Build workflow `wf_fe3965af-0b7`: nine builders in `.worktrees/r-*` on `build/2026-12-21-*`, base
  `wip/d159-base` (ffbcadf). A finished branch is replayed with
  `git rebase --onto 36f3969 wip/d159-base build/2026-12-21-<name>` and merged into the run branch.
- Card run `wb-shorts-c1-2026-12-21` (191 sites, Machu Picchu among them): stage write, fleet
  `wf_2340a7d2-675`; its step script is `final-2026-12-21/drivers/cards/card_step.py`. It ends at the
  first web stage and goes on after the Wikipedia download.
- Wikipedia download at 3,700 of 4,732.
- No production write in this campaign yet.

## Earlier (2026-12-21 21:35)

- Goal set by the owner, with the yes to the 37 new sites (D164).
- C: 61 GB free (D163 carried out). RAM about 3.6 GB free: WSL holds 12.9 GB.
- Running: agent "D159" (moves every role to Opus 5.6, one local commit); the Wikipedia download into
  `output/remediation/cache/reopen-2026-12-21/wiki_cache` (4,732 pages, one request at a time, 750 done;
  no other Wikimedia access until it ends, about 22:55).
- Next: build phase (specs in `C:/tmp/reopen-2026-12-21/specs/`), then the site review (P1), then the
  card run for the 216 sites whose text is Wikipedia-based (Machu Picchu 4f366f34 among them).
