-- Assertions after 100, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
BEGIN;
DO $$
DECLARE
  t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['composio_connections', 'composio_removals'] LOOP
    ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass), t || ': RLS off';
    ASSERT (SELECT count(*) FROM pg_policies WHERE tablename = t) = 0, t || ': no policy expected';
    ASSERT NOT EXISTS (SELECT 1 FROM information_schema.role_table_grants
      WHERE table_name = t AND grantee IN ('anon', 'authenticated', 'PUBLIC')), t || ': anon/authenticated granted';
  END LOOP;
  ASSERT NOT has_function_privilege('anon', 'public.keep_composio_removal()', 'EXECUTE')
    AND NOT has_function_privilege('anon', 'public.forget_composio_connections()', 'EXECUTE'), 'anon may call a trigger function';
  ASSERT (SELECT count(*) FROM pg_trigger WHERE tgrelid = 'public.composio_connections'::regclass AND NOT tgisinternal) = 1,
    'one trigger';
END $$;

INSERT INTO auth.users (id) VALUES
  ('00000000-0000-0000-0000-0000000000a1'), ('00000000-0000-0000-0000-0000000000a2'), ('00000000-0000-0000-0000-0000000000a3');

SET LOCAL ROLE service_role;
INSERT INTO public.tools (id, name) VALUES
  ('00000000-0000-0000-0000-0000000000b1', 'plain'), ('00000000-0000-0000-0000-0000000000b2', 'plain too');
INSERT INTO public.tools (id, name, auth_method, composio_toolkit, composio_actions) VALUES
  ('00000000-0000-0000-0000-0000000000c1', 'Gmail', 'composio', 'gmail', '["GMAIL_FETCH_EMAILS"]'),
  ('00000000-0000-0000-0000-0000000000c2', 'Slack', 'composio', 'slack', '[]');
INSERT INTO public.composio_connections (tool_id, user_id, connected_account_id) VALUES
  ('00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000a1', 'gmail of 1'),
  ('00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000a2', 'gmail of 2'),
  ('00000000-0000-0000-0000-0000000000c2', '00000000-0000-0000-0000-0000000000a1', 'slack of 1'),
  ('00000000-0000-0000-0000-0000000000c2', '00000000-0000-0000-0000-0000000000a3', 'slack of 3');

DO $$
BEGIN
  ASSERT (SELECT composio_toolkit IS NULL AND composio_auth_config_id = '' AND composio_actions = '[]'
          FROM public.tools WHERE name = 'plain'), 'defaults of tools';
  ASSERT (SELECT bool_and(status = 'pending' AND account_label = '') FROM public.composio_connections), 'defaults';
  BEGIN
    INSERT INTO public.tools (id, name, composio_toolkit) VALUES (gen_random_uuid(), 'Gmail again', 'gmail');
    RAISE EXCEPTION 'an app twice was taken';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO public.composio_connections (tool_id, user_id, connected_account_id)
      VALUES ('00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000a1', 'second');
    RAISE EXCEPTION 'two accounts of one person and app were taken';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  BEGIN
    UPDATE public.composio_connections SET status = 'other';
    RAISE EXCEPTION 'an unknown status was taken';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  -- One connection, then an app with all of its connections.
  DELETE FROM public.composio_connections WHERE connected_account_id = 'gmail of 1';
  ASSERT (SELECT array_agg(connected_account_id) FROM public.composio_removals) = ARRAY['gmail of 1'], 'a connection';
  DELETE FROM public.tools WHERE composio_toolkit = 'gmail';
  ASSERT (SELECT count(*) FROM public.composio_removals WHERE connected_account_id = 'gmail of 2') = 1, 'an app';
END $$;

-- A person, as the service of the accounts deletes them: its database user has no right on the tables of the backend.
RESET ROLE;
CREATE ROLE accounts_of_the_test NOLOGIN BYPASSRLS; -- as the owner of the table
GRANT USAGE ON SCHEMA auth TO accounts_of_the_test;
GRANT SELECT, DELETE ON auth.users TO accounts_of_the_test;
SET LOCAL ROLE accounts_of_the_test;
DELETE FROM auth.users WHERE id = '00000000-0000-0000-0000-0000000000a1';
RESET ROLE;
DO $$
BEGIN
  ASSERT (SELECT array_agg(connected_account_id ORDER BY connected_account_id) FROM public.composio_removals)
    = ARRAY['gmail of 1', 'gmail of 2', 'slack of 1'], 'a person';
  ASSERT (SELECT bool_and(attempts = 0 AND next_try_at <= now()) FROM public.composio_removals), 'due at once';
  ASSERT (SELECT count(*) FROM public.composio_connections) = 1, 'the connection of somebody else is kept';
END $$;
ROLLBACK;
