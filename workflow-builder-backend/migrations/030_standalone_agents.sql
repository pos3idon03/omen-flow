-- ============================================================
-- Standalone Agents – Tables for the agent playground
-- ============================================================

-- 1. standalone_agents – stores agent definitions independent of workflows
CREATE TABLE IF NOT EXISTS public.standalone_agents (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL,
    description   text NOT NULL DEFAULT '',
    config        jsonb NOT NULL DEFAULT '{}',
    department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz
);

CREATE INDEX IF NOT EXISTS idx_standalone_agents_created
    ON public.standalone_agents(created_at DESC);

-- 2. agent_chat_history – persistent chat sessions per standalone agent
CREATE TABLE IF NOT EXISTS public.agent_chat_history (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id    uuid NOT NULL REFERENCES public.standalone_agents(id) ON DELETE CASCADE,
    thread_id   text NOT NULL,
    role        text NOT NULL,
    content     text NOT NULL DEFAULT '',
    tool_calls  jsonb NOT NULL DEFAULT '[]',
    attachments jsonb NOT NULL DEFAULT '[]',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_chat_agent_thread
    ON public.agent_chat_history(agent_id, thread_id, created_at);

-- Grant access to Supabase roles
GRANT ALL ON TABLE public.standalone_agents    TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.agent_chat_history   TO anon, authenticated, service_role;

NOTIFY pgrst, 'reload schema';
