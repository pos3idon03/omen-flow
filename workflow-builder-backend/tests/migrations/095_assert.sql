-- Assertions after 095. Leaves nothing behind.
\set ON_ERROR_STOP 1
DO $$
BEGIN
  ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.video_jobs'::regclass), 'RLS off';
  ASSERT (SELECT count(*) FROM pg_policies WHERE tablename = 'video_jobs') = 0, 'no policy expected';
  ASSERT (SELECT string_agg(column_name || ':' || data_type || ':' || is_nullable, ',' ORDER BY ordinal_position)
          FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'video_jobs')
       = 'id:uuid:NO,thread_id:text:NO,workflow_id:uuid:YES,user_id:text:YES,caller:jsonb:NO,vendor_name:text:NO,'
         'model_name:text:NO,base_url:text:YES,key_fingerprint:text:YES,request:jsonb:YES,provider_job_id:text:YES,polling_url:text:YES,'
         'status:text:NO,reason:text:YES,storage_path:text:YES,cost_usd:numeric:YES,cost_counted:boolean:NO,'
         'lease_until:timestamp with time zone:NO,told:boolean:NO,'
         'created_at:timestamp with time zone:NO,updated_at:timestamp with time zone:NO', 'columns';
  ASSERT (SELECT string_agg(indexname, ',' ORDER BY indexname) FROM pg_indexes WHERE tablename = 'video_jobs')
       = 'idx_video_jobs_open,idx_video_jobs_thread,idx_video_jobs_workflow,video_jobs_pkey', 'indexes';
  ASSERT NOT EXISTS (SELECT 1 FROM information_schema.role_table_grants
          WHERE table_name = 'video_jobs' AND grantee IN ('anon', 'authenticated', 'PUBLIC')), 'anon/authenticated granted';
  ASSERT (SELECT count(*) FROM information_schema.role_table_grants
          WHERE table_name = 'video_jobs' AND grantee = 'service_role') = 7, 'service_role grants';
END $$;

BEGIN;
INSERT INTO public.workflows (id, name) VALUES ('00000000-0000-0000-0000-000000000095', '095');
SET LOCAL ROLE service_role;
INSERT INTO public.video_jobs (thread_id, workflow_id, vendor_name, model_name, request, lease_until)
  VALUES ('t1', '00000000-0000-0000-0000-000000000095', 'openrouter', 'maker/video', '{"prompt": "a lake"}', now() - interval '1 minute');
DO $$
DECLARE
  bad text;
  held timestamptz;
  taken timestamptz;
  n int;
BEGIN
  ASSERT (SELECT status = 'ordering' AND caller = '{}' AND NOT told AND NOT cost_counted AND cost_usd IS NULL
             AND id IS NOT NULL AND created_at IS NOT NULL AND updated_at IS NOT NULL FROM public.video_jobs), 'defaults';

  FOREACH bad IN ARRAY ARRAY[
      'status = ''done''',
      'request = NULL',                                          -- open, but it could not be ordered again
      'status = ''making''',                                     -- without the job of the provider
      'status = ''stored'', request = NULL',                     -- without the file
      'status = ''stored'', storage_path = ''v.mp4''',           -- over, but keeps what the person wrote
      'status = ''failed''',
      'status = ''lost''',
      'told = true',                                             -- there is nothing to tell yet
      'status = ''making'', provider_job_id = ''j'', told = true',
      'cost_usd = -0.01'] LOOP
    BEGIN
      EXECUTE 'UPDATE public.video_jobs SET ' || bad;
      RAISE EXCEPTION 'taken: %', bad;
    EXCEPTION WHEN check_violation THEN NULL;
    END;
  END LOOP;

  -- A holder that was away too long: the finisher has the row now, and the old lease renews nothing.
  SELECT lease_until INTO held FROM public.video_jobs;
  UPDATE public.video_jobs SET lease_until = now() + interval '2 minutes'
    WHERE NOT told AND lease_until < now() RETURNING lease_until INTO taken;
  ASSERT taken IS NOT NULL, 'a lease that is over';
  UPDATE public.video_jobs SET lease_until = now() + interval '3 minutes' WHERE lease_until = held;
  GET DIAGNOSTICS n = ROW_COUNT;
  ASSERT n = 0, 'the old holder renewed it';
  UPDATE public.video_jobs SET lease_until = now() + interval '3 minutes' WHERE NOT told AND lease_until < now();
  GET DIAGNOSTICS n = ROW_COUNT;
  ASSERT n = 0, 'taken while the lease holds';
  UPDATE public.video_jobs SET lease_until = now() + interval '3 minutes' WHERE lease_until = taken;
  GET DIAGNOSTICS n = ROW_COUNT;
  ASSERT n = 1, 'the holder could not renew it';

  -- The way of a job.
  UPDATE public.video_jobs SET status = 'making', provider_job_id = 'j', polling_url = 'https://openrouter.ai/api/v1/videos/j';
  UPDATE public.video_jobs SET status = 'stored', storage_path = 'v.mp4', request = NULL, cost_usd = 0.25;
  UPDATE public.video_jobs SET cost_counted = true WHERE NOT cost_counted;
  UPDATE public.video_jobs SET told = true WHERE NOT told;
  GET DIAGNOSTICS n = ROW_COUNT;
  ASSERT n = 1, 'told';
END $$;
RESET ROLE;

DELETE FROM public.workflows WHERE id = '00000000-0000-0000-0000-000000000095';
DO $$
DECLARE r text;
BEGIN
  ASSERT (SELECT workflow_id IS NULL FROM public.video_jobs WHERE thread_id = 't1'), 'the row goes with its workflow';
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    EXECUTE format('SET LOCAL ROLE %I', r);
    BEGIN
      PERFORM 1 FROM public.video_jobs;
      RAISE EXCEPTION '% could read', r;
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    RESET ROLE;
  END LOOP;
END $$;

-- The indexes, with many jobs that are over, and the conditions as PostgREST writes them.
INSERT INTO public.video_jobs (thread_id, vendor_name, model_name, status, told, lease_until)
  SELECT 'over-' || i, 'openrouter', 'maker/video', 'failed', true, now() - interval '1 day' FROM generate_series(1, 5000) i;
INSERT INTO public.video_jobs (thread_id, vendor_name, model_name, request, lease_until)
  SELECT 'open-' || i, 'openrouter', 'maker/video', '{}', now() - interval '1 minute' FROM generate_series(1, 5) i;
ANALYZE public.video_jobs;
DO $$
DECLARE
  q text[];
  line text;
  plan text;
BEGIN
  FOREACH q SLICE 1 IN ARRAY ARRAY[
      ['idx_video_jobs_open', 'SELECT * FROM public.video_jobs WHERE told = false AND lease_until < now() ORDER BY lease_until LIMIT 10'],
      ['idx_video_jobs_open', 'SELECT caller FROM public.video_jobs WHERE told = false AND user_id = ''u'' AND status IN (''ordering'', ''making'') AND created_at > now() - interval ''2 hours'''],
      ['idx_video_jobs_thread', 'DELETE FROM public.video_jobs WHERE thread_id = ''over-7''']] LOOP
    plan := '';
    FOR line IN EXECUTE 'EXPLAIN ' || q[2] LOOP plan := plan || line || E'\n'; END LOOP;
    ASSERT plan LIKE '%' || q[1] || '%', plan;
  END LOOP;
END $$;
ROLLBACK;
