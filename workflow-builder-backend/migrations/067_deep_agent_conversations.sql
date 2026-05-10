-- ============================================================
-- Deep Agent Orchestrator – conversation and message tables
-- Stores ad-hoc deep-agent conversations initiated from the
-- chat-frontend home page.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.deep_agent_conversations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     text NOT NULL,
    title       text NOT NULL DEFAULT 'New Deep Agent Chat',
    status      text NOT NULL DEFAULT 'planning'
                    CHECK (status IN ('planning', 'awaiting_approval', 'executing', 'completed', 'failed')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_deep_agent_conv_user
    ON public.deep_agent_conversations (user_id, created_at DESC);

ALTER TABLE public.deep_agent_conversations ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS public.deep_agent_messages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES public.deep_agent_conversations(id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content         text NOT NULL DEFAULT '',
    message_type    text NOT NULL DEFAULT 'message'
                        CHECK (message_type IN ('message', 'plan', 'plan_feedback', 'step_result')),
    metadata        jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_deep_agent_msg_conv
    ON public.deep_agent_messages (conversation_id, created_at);

ALTER TABLE public.deep_agent_messages ENABLE ROW LEVEL SECURITY;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
