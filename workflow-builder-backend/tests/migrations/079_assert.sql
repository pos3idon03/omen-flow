-- Assertions about deep_agent_messages.message_type. Leaves nothing behind.
-- Usage: psql -v closing=0|1 -f 079_assert.sql (1: after 079, 0: before it)
\set ON_ERROR_STOP 1

BEGIN;
SELECT set_config('test.closing', :'closing', true);
DO $$
DECLARE conversation uuid; kind text; accepted text[] := '{}';
BEGIN
  INSERT INTO public.deep_agent_conversations (user_id) VALUES ('probe') RETURNING id INTO conversation;
  FOREACH kind IN ARRAY ARRAY['message', 'plan', 'plan_feedback', 'step_result', 'execution_done', 'unknown', ''] LOOP
    BEGIN
      INSERT INTO public.deep_agent_messages (conversation_id, role, message_type) VALUES (conversation, 'system', kind);
      accepted := accepted || kind;
    EXCEPTION WHEN check_violation THEN NULL;
    END;
  END LOOP;
  ASSERT accepted = ARRAY['message', 'plan', 'plan_feedback', 'step_result']
      || CASE WHEN current_setting('test.closing') = '1' THEN ARRAY['execution_done'] ELSE '{}' END,
    format('accepted: %s', accepted);
  ASSERT (SELECT count(*) FROM pg_constraint WHERE conrelid = 'public.deep_agent_messages'::regclass
          AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%message_type%') = 1, 'one check on message_type';
  ASSERT (SELECT count(*) FROM public.deep_agent_messages WHERE content = 'kept') = 4, 'old messages lost';
END $$;
ROLLBACK;
