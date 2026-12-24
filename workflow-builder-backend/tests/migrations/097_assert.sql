-- Assertions after 097, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  t text;
  difference text;
BEGIN
  FOREACH t IN ARRAY ARRAY['planner_conversations', 'planner_messages'] LOOP
    ASSERT to_regclass('public.workflow_' || t) IS NOT NULL, t || ' missing';
    -- planning_runs.py works on the tables of both planners, so they must stay the same.
    WITH described AS (
      SELECT c.relname AS of, format('column %s %s %s %s %s', a.attnum, a.attname, format_type(a.atttypid, a.atttypmod),
                                     a.attnotnull, pg_get_expr(d.adbin, d.adrelid)) AS what
      FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
      LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
      WHERE c.relnamespace = 'public'::regnamespace
      UNION ALL
      SELECT c.relname, pg_get_constraintdef(k.oid) FROM pg_class c JOIN pg_constraint k ON k.conrelid = c.oid
      WHERE c.relnamespace = 'public'::regnamespace
      UNION ALL
      SELECT tablename, indexdef FROM pg_indexes WHERE schemaname = 'public'
    ), agent AS (
      SELECT replace(what, 'agent_planner', 'workflow_planner') AS what FROM described WHERE of = 'agent_' || t
    ), workflow AS (
      SELECT what FROM described WHERE of = 'workflow_' || t
        AND what !~ '\yworkflow_id\y' -- 098 adds it to this planner only; the collected schema has it
    )
    SELECT string_agg(what, E'\n') INTO difference FROM (
      (TABLE agent EXCEPT ALL TABLE workflow) UNION ALL (TABLE workflow EXCEPT ALL TABLE agent)
    ) x;
    ASSERT difference IS NULL, format('%s is not as that of the agent planner: %s', t, difference);

    t := 'workflow_' || t;
    ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass), t || ': RLS off';
    ASSERT NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = t), t || ': no policy expected';
    ASSERT NOT EXISTS (SELECT 1 FROM information_schema.role_table_grants
            WHERE table_schema = 'public' AND table_name = t AND grantee IN ('anon', 'authenticated', 'PUBLIC')),
      t || ': anon/authenticated granted';
  END LOOP;
END $$;

-- What the backend does, as the backend.
BEGIN;
SET LOCAL ROLE service_role;
INSERT INTO public.workflow_planner_conversations (id, user_id) VALUES ('00000000-0000-0000-0000-000000000097', 'u');
INSERT INTO public.workflow_planner_messages (conversation_id, role, content, message_type, metadata)
  VALUES ('00000000-0000-0000-0000-000000000097', 'assistant', 'A plan.', 'plan', '{"plan": {"nodes": [{"id": "a"}]}}');
DO $$
DECLARE
  taken int;
BEGIN
  FOR i IN 1..2 LOOP -- ``take`` in planning_runs.py: only the first gets it
    UPDATE public.workflow_planner_messages SET metadata = metadata || '{"taken_by": "run"}'
      WHERE conversation_id = '00000000-0000-0000-0000-000000000097' AND metadata->>'taken_by' IS NULL;
    GET DIAGNOSTICS taken = ROW_COUNT;
    ASSERT taken = 2 - i, format('try %s took %s', i, taken);
  END LOOP;
  ASSERT (SELECT metadata #>> '{plan,nodes,0,id}' = 'a' FROM public.workflow_planner_messages
          WHERE conversation_id = '00000000-0000-0000-0000-000000000097'), 'plan not kept';
  DELETE FROM public.workflow_planner_conversations WHERE id = '00000000-0000-0000-0000-000000000097';
  ASSERT NOT EXISTS (SELECT 1 FROM public.workflow_planner_messages
          WHERE conversation_id = '00000000-0000-0000-0000-000000000097'), 'messages outlive their conversation';
END $$;
ROLLBACK;
