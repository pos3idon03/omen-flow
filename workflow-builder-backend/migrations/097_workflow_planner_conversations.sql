-- The conversations of the workflow planner. Same columns, constraints and indexes as the tables of the
-- agent planner (049), because planning_runs.py works on both. metadata of a message holds the proposed
-- plan, and which run made or took it.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks no table that is in use.
-- To undo: DROP TABLE public.workflow_planner_messages, public.workflow_planner_conversations;
CREATE TABLE IF NOT EXISTS public.workflow_planner_conversations (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text,
    title      text NOT NULL DEFAULT 'New Planner Chat',
    created_at timestamptz NOT NULL DEFAULT now()
);

-- The conversations of a person: WHERE user_id = <id> ORDER BY created_at DESC.
CREATE INDEX IF NOT EXISTS idx_workflow_planner_conversations_user_id
    ON public.workflow_planner_conversations (user_id);

CREATE TABLE IF NOT EXISTS public.workflow_planner_messages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES public.workflow_planner_conversations(id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    message_type    text NOT NULL DEFAULT 'message',
    metadata        jsonb DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- The messages of a conversation in order, and deleting them with it.
CREATE INDEX IF NOT EXISTS idx_workflow_planner_messages_conversation_id
    ON public.workflow_planner_messages (conversation_id, created_at ASC);

-- Only the backend reads and writes these: as service_role, which bypasses RLS. The default privileges of
-- the local database grant anon and authenticated everything on a new table, so take that back, as 080 does.
ALTER TABLE public.workflow_planner_conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_planner_messages ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.workflow_planner_conversations, public.workflow_planner_messages
    FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.workflow_planner_conversations, public.workflow_planner_messages TO service_role;

NOTIFY pgrst, 'reload schema';
