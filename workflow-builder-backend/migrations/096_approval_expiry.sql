-- The deadline of an approval request. Requests of before this get none, so they never expire.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks approvals for a moment to add the column, which rewrites no rows. Building the index then reads
-- the table once, well under a second for 10,000 rows. In the transaction of migrate.sh nothing can read
-- or write approvals until both are done. CONCURRENTLY cannot run in that transaction.
-- To undo: ALTER TABLE public.approvals DROP COLUMN expires_at; the index goes with it.
ALTER TABLE public.approvals ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;

COMMENT ON COLUMN public.approvals.expires_at IS 'When a request that is still pending expires. NULL: never.';

-- list_due in app/dal/approval_dal.py, for the scheduler, every 30 seconds:
--   WHERE status = 'pending' AND expires_at <= now ORDER BY expires_at, id LIMIT n OFFSET m
-- Holds only the open requests that have a deadline, so it stays small. id is there for the order.
CREATE INDEX IF NOT EXISTS idx_approvals_expiring
    ON public.approvals(expires_at, id)
    WHERE status = 'pending' AND expires_at IS NOT NULL;

NOTIFY pgrst, 'reload schema';
