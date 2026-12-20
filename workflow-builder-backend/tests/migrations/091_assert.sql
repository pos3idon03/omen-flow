-- Assertions after 091. Leaves nothing behind.
\set ON_ERROR_STOP 1
DO $$
BEGIN
  ASSERT to_regclass('public.skills') IS NOT NULL, 'table missing';
  ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid='public.skills'::regclass), 'RLS off';
  ASSERT (SELECT count(*) FROM pg_policies WHERE tablename='skills') = 0, 'no policy expected';
  ASSERT (SELECT string_agg(column_name || ':' || data_type || ':' || is_nullable, ',' ORDER BY ordinal_position)
          FROM information_schema.columns WHERE table_schema='public' AND table_name='skills')
       = 'id:uuid:NO,name:text:NO,description:text:NO,body:text:NO,header:jsonb:NO,files:jsonb:NO,'
         'has_scripts:boolean:NO,source:text:NO,source_url:text:YES,'
         'created_at:timestamp with time zone:NO,updated_at:timestamp with time zone:YES', 'columns';
  ASSERT NOT EXISTS (SELECT 1 FROM information_schema.role_table_grants
          WHERE table_name='skills' AND grantee IN ('anon','authenticated','PUBLIC')), 'anon/authenticated granted';
  ASSERT (SELECT count(*) FROM information_schema.role_table_grants
          WHERE table_name='skills' AND grantee='service_role') = 7, 'service_role grants';
END $$;

BEGIN;
SET LOCAL ROLE service_role;
INSERT INTO public.skills (id, name, description, source)
  VALUES ('00000000-0000-0000-0000-000000000001', 'web-research', 'Researches.', 'upload');
DO $$
BEGIN
  ASSERT (SELECT header = '{}' AND files = '{}' AND body = '' AND NOT has_scripts
          FROM public.skills WHERE name='web-research'), 'defaults';
  BEGIN
    INSERT INTO public.skills (id, name, description, source)
      VALUES ('00000000-0000-0000-0000-000000000002', 'web-research', 'Again.', 'editor');
    RAISE EXCEPTION 'a name twice was taken';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO public.skills (id, name, description, source)
      VALUES ('00000000-0000-0000-0000-000000000003', 'other', 'Other.', 'somewhere');
    RAISE EXCEPTION 'an unknown source was taken';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
END $$;
RESET ROLE;
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
    EXECUTE format('SET LOCAL ROLE %I', r);
    BEGIN
      PERFORM 1 FROM public.skills;
      RAISE EXCEPTION '% could read', r;
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    RESET ROLE;
  END LOOP;
END $$;
ROLLBACK;
