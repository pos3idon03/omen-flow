-- Assertions after 080. Leaves nothing behind.
\set ON_ERROR_STOP 1
DO $$
DECLARE n int;
BEGIN
  ASSERT to_regclass('public.conversation_owners') IS NOT NULL, 'table missing';
  ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid='public.conversation_owners'::regclass), 'RLS off';
  ASSERT (SELECT count(*) FROM pg_policies WHERE tablename='conversation_owners') = 0, 'no policy expected';
  ASSERT (SELECT string_agg(column_name || ':' || data_type || ':' || is_nullable, ',' ORDER BY ordinal_position)
          FROM information_schema.columns WHERE table_schema='public' AND table_name='conversation_owners')
       = 'thread_id:text:NO,user_id:text:YES,created_at:timestamp with time zone:NO', 'columns';
  ASSERT (SELECT count(*) FROM pg_constraint WHERE conrelid='public.conversation_owners'::regclass
          AND contype='p') = 1, 'primary key';
  ASSERT (SELECT count(*) FROM pg_constraint WHERE conrelid='public.conversation_owners'::regclass
          AND contype='f') = 0, 'no foreign keys';
  ASSERT (SELECT count(*) FROM pg_indexes WHERE tablename='conversation_owners') = 1, 'only the pkey index';
  ASSERT NOT EXISTS (SELECT 1 FROM information_schema.role_table_grants
          WHERE table_name='conversation_owners' AND grantee IN ('anon','authenticated','PUBLIC')), 'anon/authenticated granted';
  ASSERT (SELECT count(*) FROM information_schema.role_table_grants
          WHERE table_name='conversation_owners' AND grantee='service_role') = 7, 'service_role grants';
END $$;

BEGIN;
SET LOCAL ROLE service_role;
INSERT INTO public.conversation_owners (thread_id, user_id) VALUES ('thread_probe', 'dev-local-user');
INSERT INTO public.conversation_owners (thread_id, user_id) VALUES ('thread_probe', 'someone-else') ON CONFLICT (thread_id) DO NOTHING;
INSERT INTO public.conversation_owners (thread_id) VALUES ('thread_shared');
DO $$
BEGIN
  ASSERT (SELECT user_id FROM public.conversation_owners WHERE thread_id='thread_probe') = 'dev-local-user', 'first claim must win';
  ASSERT (SELECT user_id IS NULL FROM public.conversation_owners WHERE thread_id='thread_shared'), 'null owner';
  ASSERT (SELECT created_at FROM public.conversation_owners WHERE thread_id='thread_probe') IS NOT NULL, 'created_at';
END $$;
RESET ROLE;
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
    EXECUTE format('SET LOCAL ROLE %I', r);
    BEGIN
      PERFORM 1 FROM public.conversation_owners;
      RAISE EXCEPTION '% could read', r;
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    RESET ROLE;
  END LOOP;
END $$;
ROLLBACK;
