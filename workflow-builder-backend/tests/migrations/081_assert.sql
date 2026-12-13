-- Assertions after 081, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
BEGIN;
DO $$
DECLARE
  bad text;
BEGIN
  -- The whole definition: an index of that name with other columns would pass IF NOT EXISTS.
  SELECT string_agg(want.name || ' is ' || COALESCE(i.indexdef, 'missing'), E'\n') INTO bad
  FROM (VALUES
    ('idx_approvals_thread', 'CREATE INDEX idx_approvals_thread ON public.approvals USING btree (thread_id)'),
    ('idx_approvals_plan_run', 'CREATE INDEX idx_approvals_plan_run ON public.approvals USING btree (((metadata ->> ''plan_run_id''::text))) WHERE ((metadata ->> ''plan_run_id''::text) IS NOT NULL)'),
    ('idx_approvals_resolved', 'CREATE INDEX idx_approvals_resolved ON public.approvals USING btree (resolved_at)'),
    ('idx_approvals_not_resumed', 'CREATE INDEX idx_approvals_not_resumed ON public.approvals USING btree (resolved_at) WHERE ((status = ANY (ARRAY[''approved''::text, ''rejected''::text])) AND ((metadata ->> ''resume_started_at''::text) IS NULL) AND ((metadata ->> ''resume_given_up_at''::text) IS NULL))'),
    -- From 026. The searches of the activity log rely on these two, so 081 adds none there.
    ('idx_logger_activity_thread_created', 'CREATE INDEX idx_logger_activity_thread_created ON public.logger_activity USING btree (thread_id, created_at DESC)'),
    ('idx_logger_activity_event_created', 'CREATE INDEX idx_logger_activity_event_created ON public.logger_activity USING btree (event_type, created_at DESC)')
  ) AS want(name, def)
  LEFT JOIN pg_indexes i ON i.schemaname = 'public' AND i.indexname = want.name
  WHERE i.indexdef IS DISTINCT FROM want.def;
  ASSERT bad IS NULL, bad;
END $$;

INSERT INTO public.approvals (workflow_id, thread_id, status, resolved_at, interrupt_data, metadata, created_at)
SELECT 'w', 'thread_' || (g / 2), CASE WHEN g > 4950 THEN 'pending' ELSE 'approved' END,
       CASE WHEN g <= 4950 THEN now() - interval '1 minute' * (5000 - g) END, '{"interrupt_id": "i"}',
       CASE WHEN g <= 4950 THEN '{"resume_queued_at": "x", "resume_started_at": "x"}'::jsonb ELSE '{}' END
         || CASE WHEN g % 5 = 0 THEN jsonb_build_object('plan_run_id', 'p' || g / 10) ELSE '{}' END,
       now() - interval '1 minute' * (5060 - g)
FROM generate_series(1, 5000) g;
INSERT INTO public.logger_activity (thread_id, event_type, created_at)
SELECT 'thread_' || (g / 10), CASE g % 10 WHEN 0 THEN 'workflow_started' WHEN 9 THEN 'workflow_completed' ELSE 'llm_response' END,
       now() - interval '1 minute' * (20000 - g)
FROM generate_series(1, 20000) g;
ANALYZE public.approvals;
ANALYZE public.logger_activity;

-- Each search of the two data access files, as PostgREST sends it: values and also the
-- keys of the JSON are parameters without a type. The seventh run may use a generic plan.
-- For a short time span either index on resolved_at is right; for an open one only the small one.
DO $$
DECLARE
  s record;
  line text;
  plan text;
BEGIN
  FOR s IN SELECT * FROM (VALUES
    ('idx_approvals_thread', $q$SELECT * FROM public.approvals WHERE thread_id = $1$q$, $a$'thread_7'$a$),
    ('idx_approvals_thread', $q$SELECT * FROM public.approvals WHERE workflow_id = $1 AND thread_id = $2 ORDER BY created_at$q$, $a$'w', 'thread_7'$a$),
    ('idx_approvals_plan_run', $q$SELECT * FROM public.approvals WHERE metadata->>$1 = $2$q$, $a$'plan_run_id', 'p7'$a$),
    ('idx_approvals_resolved', $q$SELECT thread_id, resolved_at FROM public.approvals WHERE resolved_at >= $1 ORDER BY resolved_at LIMIT $2$q$, $a$now() - interval '1 day', 20$a$),
    ('idx_approvals_(not_resumed|resolved)', $q$SELECT * FROM public.approvals WHERE status = ANY ($1) AND resolved_at > $2 AND resolved_at < $3
       AND NOT interrupt_data->>$4 IS NULL AND metadata->>$5 IS NULL AND metadata->>$6 IS NULL AND metadata->>$7 IS NULL ORDER BY resolved_at LIMIT $8$q$,
     $a$'{approved,rejected}', now() - interval '1 day', now(), 'interrupt_id', 'resume_queued_at', 'resume_started_at', 'resume_given_up_at', 50$a$),
    ('idx_approvals_(not_resumed|resolved)', $q$SELECT * FROM public.approvals WHERE status = ANY ($1) AND resolved_at > $2 AND resolved_at < $3
       AND NOT interrupt_data->>$4 IS NULL AND NOT metadata->>$5 IS NULL AND metadata->>$6 IS NULL AND metadata->>$7 IS NULL ORDER BY resolved_at, id LIMIT $8$q$,
     $a$'{approved,rejected}', now() - interval '1 day', now(), 'interrupt_id', 'resume_queued_at', 'resume_started_at', 'resume_given_up_at', 50$a$),
    ('idx_approvals_not_resumed', $q$SELECT * FROM public.approvals WHERE status = ANY ($1) AND resolved_at < $2
       AND NOT interrupt_data->>$3 IS NULL AND metadata->>$4 IS NULL AND metadata->>$5 IS NULL ORDER BY resolved_at LIMIT $6$q$,
     $a$'{approved,rejected}', now() - interval '1 day', 'interrupt_id', 'resume_started_at', 'resume_given_up_at', 50$a$),
    ('idx_logger_activity_thread_created', $q$SELECT * FROM public.logger_activity WHERE created_at >= $1 AND thread_id = $2 AND event_type = ANY ($3) ORDER BY created_at DESC LIMIT $4$q$,
     $a$now() - interval '30 days', 'thread_7', '{workflow_started,workflow_completed}', 1$a$),
    ('idx_logger_activity_event_created', $q$SELECT * FROM public.logger_activity WHERE created_at >= $1 AND event_type = ANY ($2) ORDER BY created_at LIMIT $3$q$,
     $a$now() - interval '3 days', '{workflow_started,workflow_resumed,trigger_started}', 20$a$),
    ('idx_logger_activity_event_created', $q$SELECT DISTINCT ON (thread_id) thread_id, event_type, created_at FROM public.logger_activity WHERE created_at >= $1 AND event_type = ANY ($2) ORDER BY thread_id, created_at DESC$q$,
     $a$now() - interval '1 day', '{workflow_started,workflow_completed}'$a$)
  ) AS v(index_name, query, args)
  LOOP
    EXECUTE 'PREPARE q AS ' || s.query;
    FOR i IN 1..6 LOOP EXECUTE 'EXPLAIN ANALYZE EXECUTE q(' || s.args || ')'; END LOOP;
    plan := '';
    FOR line IN EXECUTE 'EXPLAIN EXECUTE q(' || s.args || ')' LOOP plan := plan || line || E'\n'; END LOOP;
    DEALLOCATE q;
    ASSERT plan ~ s.index_name, format('%s not used for %s%s%s', s.index_name, s.query, E'\n', plan);
  END LOOP;
END $$;
ROLLBACK;
