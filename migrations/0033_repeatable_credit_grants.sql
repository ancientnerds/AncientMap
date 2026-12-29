-- Deploy with the Lyra startup that no longer rewrites NULL periods.
-- Role grants retain the (user_id, reason, grant_period) unique constraint.
-- Repeated purchases, stakes and founder adjustments are separate ledger events.
-- Do not infer the original period of rows rewritten by older releases.
DROP INDEX IF EXISTS uq_credit_grants_one_time;
