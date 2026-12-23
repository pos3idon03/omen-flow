-- Assertions after 096, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
BEGIN;
DO $$
DECLARE
  def text;
BEGIN
  ASSERT (SELECT data_type = 'timestamp with time zone' AND is_nullable = 'YES' AND column_default IS NULL
          FROM information_schema.columns
          WHERE table_schema = 'public' AND table_name = 'approvals' AND column_name = 'expires_at'),
    'expires_at is missing or not a nullable timestamptz without default';
  SELECT indexdef INTO def FROM pg_indexes WHERE schemaname = 'public' AND indexname = 'idx_approvals_expiring';
  ASSERT def IS NOT DISTINCT FROM
    'CREATE INDEX idx_approvals_expiring ON public.approvals USING btree (expires_at, id) WHERE ((status = ''pending''::text) AND (expires_at IS NOT NULL))',
    format('idx_approvals_expiring is %s', COALESCE(def, 'missing'));
END $$;

-- 4000 answered, 1000 pending: 500 without a deadline, 480 with a later one, 20 overdue.
INSERT INTO public.approvals (workflow_id, thread_id, status, expires_at)
SELECT 'w', 'thread_' || g, CASE WHEN g > 4000 THEN 'pending' ELSE 'approved' END,
       CASE WHEN g <= 4000 THEN now() - interval '1 day'
            WHEN g > 4980 THEN now() - interval '1 minute' * (g - 4980)
            WHEN g > 4500 THEN now() + interval '1 day' END
FROM generate_series(1, 5000) g;
ANALYZE public.approvals;

-- list_due as PostgREST sends it, with parameters. The seventh run may use a generic plan.
DO $$
DECLARE
  line text;
  plan text := '';
  found bigint;
BEGIN
  PREPARE q AS SELECT id FROM public.approvals WHERE status = $1 AND expires_at <= $2 ORDER BY expires_at, id LIMIT $3 OFFSET $4;
  FOR i IN 1..6 LOOP EXECUTE 'EXPLAIN ANALYZE EXECUTE q(''pending'', now(), 50, 0)'; END LOOP;
  FOR line IN EXECUTE 'EXPLAIN EXECUTE q(''pending'', now(), 50, 0)' LOOP plan := plan || line || E'\n'; END LOOP;
  DEALLOCATE q;
  ASSERT plan ~ 'idx_approvals_expiring' AND plan !~ 'Sort', format('index not used, or sorted: %s', plan);
  SELECT count(*) INTO found FROM public.approvals WHERE status = 'pending' AND expires_at <= now();
  ASSERT found = 20, format('%s overdue, not 20', found);
END $$;
ROLLBACK;
