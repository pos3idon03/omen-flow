-- Assertions after 098, also for a database made from deployment/scripts. Leaves nothing behind.
\set ON_ERROR_STOP 1
BEGIN;
DO $$
DECLARE
  t text := 'workflow_planner_conversations';
  def text;
BEGIN
  ASSERT (SELECT data_type = 'uuid' AND is_nullable = 'YES' AND column_default IS NULL
          FROM information_schema.columns
          WHERE table_schema = 'public' AND table_name = t AND column_name = 'workflow_id'),
    'workflow_id is missing or not a nullable uuid without default';
  SELECT string_agg(pg_get_constraintdef(oid), '; ') INTO def FROM pg_constraint
    WHERE conrelid = ('public.' || t)::regclass AND contype = 'f'; -- a second one if repeating adds it again
  ASSERT def IS NOT DISTINCT FROM 'FOREIGN KEY (workflow_id) REFERENCES workflows(id) ON DELETE CASCADE',
    format('foreign keys: %s', COALESCE(def, 'none'));
  SELECT string_agg(indexdef, '; ') INTO def FROM pg_indexes
    WHERE schemaname = 'public' AND tablename = t AND indexdef ~ '\(workflow_id\)';
  ASSERT def IS NOT DISTINCT FROM
    'CREATE INDEX idx_workflow_planner_conversations_workflow_id ON public.workflow_planner_conversations USING btree (workflow_id) WHERE (workflow_id IS NOT NULL)',
    format('indexes on workflow_id: %s', COALESCE(def, 'none'));

  ASSERT (SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || t)::regclass), 'RLS off';
  ASSERT NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname = 'public' AND tablename = t), 'no policy expected';
  ASSERT NOT EXISTS (SELECT 1 FROM information_schema.column_privileges -- those of the table too
          WHERE table_schema = 'public' AND table_name = t AND grantee IN ('anon', 'authenticated', 'PUBLIC')),
    'anon/authenticated granted';
END $$;

-- 100 people with 300 conversations each: 270 about a new workflow, 30 about one of 100 saved ones.
INSERT INTO public.workflows (id, name) SELECT md5('w' || g)::uuid, 'w' || g FROM generate_series(0, 99) g;
INSERT INTO public.workflow_planner_conversations (user_id, workflow_id, created_at)
SELECT 'p' || p, CASE WHEN c <= 30 THEN md5('w' || (p + c) % 100)::uuid END, now() - interval '1 hour' * c
FROM generate_series(1, 100) p, generate_series(1, 300) c;
INSERT INTO public.workflow_planner_messages (conversation_id, role, content)
SELECT id, 'user', 'Change it.' FROM public.workflow_planner_conversations WHERE user_id = 'p1';
ANALYZE public.workflow_planner_conversations;

-- The lists of a person, and the cascade as Postgres sends it: none may read the whole table.
DO $$
DECLARE
  q text;
  line text;
  plan text;
BEGIN
  FOREACH q IN ARRAY ARRAY[
    'SELECT * FROM public.workflow_planner_conversations WHERE user_id = ''p1'' AND workflow_id = md5(''w2'')::uuid ORDER BY created_at DESC LIMIT 50',
    'SELECT * FROM public.workflow_planner_conversations WHERE user_id = ''p1'' AND workflow_id IS NULL ORDER BY created_at DESC LIMIT 50',
    'DELETE FROM ONLY public.workflow_planner_conversations WHERE md5(''w2'')::uuid OPERATOR(pg_catalog.=) workflow_id'
  ] LOOP
    plan := '';
    FOR line IN EXECUTE 'EXPLAIN ' || q LOOP plan := plan || line || E'\n'; END LOOP;
    ASSERT plan ~ 'idx_workflow_planner_conversations_' AND plan !~ 'Seq Scan', format('%s reads the whole table: %s', q, plan);
  END LOOP;
END $$;

-- What the backend does, as the backend.
SET LOCAL ROLE service_role;
DO $$
DECLARE
  w uuid := md5('w2')::uuid; -- p1 has one conversation about it
BEGIN
  ASSERT (SELECT count(*) = 30 FROM public.workflow_planner_conversations WHERE workflow_id = w), 'not 30 about w2';
  DELETE FROM public.workflows WHERE id = w;
  ASSERT NOT EXISTS (SELECT 1 FROM public.workflow_planner_conversations WHERE workflow_id = w),
    'conversations outlive their workflow';
  ASSERT (SELECT count(*) = 299 FROM public.workflow_planner_messages m
          JOIN public.workflow_planner_conversations c ON c.id = m.conversation_id WHERE c.user_id = 'p1')
     AND (SELECT count(*) = 299 FROM public.workflow_planner_messages WHERE content = 'Change it.'),
    'the messages did not go with their conversation, or others went too';
  ASSERT (SELECT count(*) = 27000 FROM public.workflow_planner_conversations
          WHERE workflow_id IS NULL AND user_id LIKE 'p%'), 'conversations about a new workflow were deleted';
  BEGIN
    INSERT INTO public.workflow_planner_conversations (user_id, workflow_id) VALUES ('p1', w);
    ASSERT false, 'a conversation about a workflow that does not exist was saved';
  EXCEPTION WHEN foreign_key_violation THEN NULL;
  END;
END $$;
ROLLBACK;
