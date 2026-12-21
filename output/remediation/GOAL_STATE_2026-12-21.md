# State of the goal of 2026-12-21 (resume point)

Newest entry first. Rules: `GOAL_2026-12-21.md`. Times are UTC.

## Now (2026-12-21 23:30)

- The laptop was restarted by accident at 22:37 (nothing lost; all files checked).
- D159 is committed (36f3969, suite 12,575 passed). All builder branches were replayed onto 2e39116; the
  running build workflow is `wf_3f82ae86-66c` (reports of finished builds:
  `C:/tmp/reopen-2026-12-21/build/reports/`). A branch is merged into the run branch as soon as its
  review says good. Merged: `review` (b555a98).
- Fresh sources: Wikipedia cache swapped in (4,732 pages, 798 changed since October; the old one lies in
  `cache/reopen-2026-12-21/wiki_cache-2026-10-08`), Wikidata harvest in
  `fields/reopen-2026-12-21/harvest`; other-language articles for the 1,609 sites without text or date or
  with a thin text (`WAVE1_SITES.jsonl`) are being fetched (one request at a time, until about 00:30).
- P1 runs: `final-2026-12-21/review/` (SNAPSHOT-1 of 23:19, round 1, 406 batches r1-b0001..0406 in
  `handoff-1`). Fleet `wf_386d7c26-977` does 1-203; then 204-406 with the same script and args. After it:
  `run.py import`, `findings`, `goal_status.py status`. No lane write may close a finding that was
  committed before the review answer: writes wait for the import.
- P2: card run `wb-shorts-c1-2026-12-21` in stage check, fleet `wf_5c43b47e-a59`; it stops at the first
  web stage.
- No production write in this campaign yet. Agents that write must not be of type Explore.

## Earlier (2026-12-21 21:35)

- Goal set by the owner, with the yes to the 37 new sites (D164).
- C: 61 GB free (D163 carried out). RAM about 3.6 GB free: WSL holds 12.9 GB.
- Running: agent "D159" (moves every role to Opus 5.6, one local commit); the Wikipedia download into
  `output/remediation/cache/reopen-2026-12-21/wiki_cache` (4,732 pages, one request at a time, 750 done;
  no other Wikimedia access until it ends, about 22:55).
- Next: build phase (specs in `C:/tmp/reopen-2026-12-21/specs/`), then the site review (P1), then the
  card run for the 216 sites whose text is Wikipedia-based (Machu Picchu 4f366f34 among them).
