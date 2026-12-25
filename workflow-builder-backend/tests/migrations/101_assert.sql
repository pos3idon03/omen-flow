-- Assertions after 101, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
BEGIN;
DO $$
BEGIN
  ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.composio_added_apps'::regclass), 'RLS off';
  ASSERT (SELECT count(*) FROM pg_policies WHERE tablename = 'composio_added_apps') = 0, 'no policy expected';
END $$;

INSERT INTO auth.users (id) VALUES ('00000000-0000-0000-0000-0000000000a1');

SET LOCAL ROLE service_role;
INSERT INTO public.tools (id, name, auth_method, composio_toolkit, composio_actions) VALUES
  ('00000000-0000-0000-0000-0000000000c1', 'Notion', 'composio', 'notion', '["NOTION_FETCH", "NOTION_CREATE"]'),
  ('00000000-0000-0000-0000-0000000000c2', 'Linear', 'composio', 'linear', '["LINEAR_LIST"]');
INSERT INTO public.composio_added_apps (tool_id, version, actions, listed) VALUES
  ('00000000-0000-0000-0000-0000000000c1', '20251222_00',
   '[{"slug": "NOTION_FETCH", "label": "Fetch", "kind": "reads", "description": "", "input_schema": {}},
     {"slug": "NOTION_CREATE", "label": "Create", "kind": "always_asks", "description": "", "input_schema": {}}]',
   '[{"slug": "NOTION_FETCH", "label": "Fetch", "kind": "reads"},
     {"slug": "NOTION_CREATE", "label": "Create", "kind": "always_asks"}]'),
  ('00000000-0000-0000-0000-0000000000c2', '20251222_00',
   '[{"slug": "LINEAR_LIST", "label": "List", "kind": "reads", "description": "", "input_schema": {}}]',
   '[{"slug": "LINEAR_LIST", "label": "List", "kind": "reads"}]');
INSERT INTO public.composio_connections (tool_id, user_id, connected_account_id) VALUES
  ('00000000-0000-0000-0000-0000000000c1', '00000000-0000-0000-0000-0000000000a1', 'notion of 1');

DO $$
DECLARE
  bad text;
BEGIN
  ASSERT (SELECT bool_and(updated_at = now()) FROM public.composio_added_apps), 'default of updated_at';
  -- No list; and a kind that is not allowed, unknown or missing, also next to a good action.
  FOREACH bad IN ARRAY ARRAY['{}', 'null', '"NOTION_FETCH"', '{"slug": "A", "kind": "reads"}',
    '[{"slug": "A", "kind": "writes"}]', '[{"slug": "A", "kind": "other"}]', '[{"slug": "A"}]',
    '[{"slug": "A", "kind": null}]', '["A"]', '[{"slug": "A", "kind": "reads"}, {"slug": "B", "kind": "writes"}]'] LOOP
    BEGIN
      -- As many in listed, so that only actions can be what is refused.
      UPDATE public.composio_added_apps SET actions = bad::jsonb, listed = CASE WHEN jsonb_typeof(bad::jsonb) = 'array'
        THEN (SELECT jsonb_agg('{"kind": "reads"}'::jsonb) FROM jsonb_array_elements(bad::jsonb)) ELSE '[]' END;
      RAISE EXCEPTION 'taken as actions: %', bad;
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
      UPDATE public.composio_added_apps SET listed = bad::jsonb, actions = CASE WHEN jsonb_typeof(bad::jsonb) = 'array'
        THEN (SELECT jsonb_agg('{"kind": "reads"}'::jsonb) FROM jsonb_array_elements(bad::jsonb)) ELSE '[]' END;
      RAISE EXCEPTION 'taken as listed: %', bad;
    EXCEPTION WHEN check_violation THEN NULL;
    END;
  END LOOP;
  -- One less, and one more, than actions.
  FOREACH bad IN ARRAY ARRAY['[]', '[{"kind": "reads"}, {"kind": "reads"}, {"kind": "reads"}]'] LOOP
    BEGIN
      UPDATE public.composio_added_apps SET listed = bad::jsonb;
      RAISE EXCEPTION 'listed and actions of different length were taken: %', bad;
    EXCEPTION WHEN check_violation THEN NULL;
    END;
  END LOOP;
  BEGIN
    UPDATE public.composio_added_apps SET version = '';
    RAISE EXCEPTION 'an empty version was taken';
  EXCEPTION WHEN check_violation THEN NULL;
  END;
  BEGIN
    INSERT INTO public.composio_added_apps (tool_id, version, actions, listed) VALUES (gen_random_uuid(), '1', '[]', '[]');
    RAISE EXCEPTION 'an app without a tool was taken';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
  -- Turning one off takes its definitions along, queues its accounts, and leaves the other alone.
  DELETE FROM public.tools WHERE composio_toolkit = 'notion';
  ASSERT (SELECT array_agg(tool_id) FROM public.composio_added_apps)
    = ARRAY['00000000-0000-0000-0000-0000000000c2'::uuid], 'cascade';
  ASSERT (SELECT count(*) FROM public.composio_removals WHERE connected_account_id = 'notion of 1') = 1, 'removal';
END $$;
RESET ROLE;

-- Really tried, not only looked up in the grants.
DO $$
DECLARE
  who text;
  what text;
BEGIN
  FOREACH who IN ARRAY ARRAY['anon', 'authenticated'] LOOP
    FOREACH what IN ARRAY ARRAY['SELECT 1 FROM public.composio_added_apps', 'DELETE FROM public.composio_added_apps',
      'UPDATE public.composio_added_apps SET version = ''2''',
      'INSERT INTO public.composio_added_apps (tool_id, version, actions, listed) VALUES (gen_random_uuid(), ''1'', ''[]'', ''[]'')'] LOOP
      BEGIN
        EXECUTE format('SET LOCAL ROLE %I', who);
        EXECUTE what;
        RAISE EXCEPTION '% may: %', who, what;
      EXCEPTION WHEN insufficient_privilege THEN NULL; -- takes the role back too
      END;
    END LOOP;
  END LOOP;
END $$;
ROLLBACK;
