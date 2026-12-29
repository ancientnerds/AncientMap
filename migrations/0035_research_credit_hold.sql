-- The start of a Theo run decides who pays for it (owner decision, 2026-12-29).
-- credit_hold is the number of credits the run reserved when it was submitted. 0 is a run
-- that started without a hold (unlimited account, frontier feeder). Once recorded it never
-- changes. reservation_released (0010) only says whether the hold is still on the account.
-- NULL means that nobody recorded the start: the run is older than this migration, a batch
-- writer queued it, or an API container of the previous version took it while the deploy was
-- building. _start_hold in api/services/theo_worker.py records it when the run is next
-- claimed or released. So the column has no default and this file fills nothing in: a 0
-- would claim that such a run started without a hold.
ALTER TABLE research_requests ADD COLUMN IF NOT EXISTS credit_hold INTEGER;
