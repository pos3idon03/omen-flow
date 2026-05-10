-- Agent access: per-user grants controlling which standalone agents a user can invoke.

CREATE TABLE IF NOT EXISTS public.agent_access (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     UUID NOT NULL,
    agent_id    UUID NOT NULL REFERENCES public.standalone_agents(id) ON DELETE CASCADE,
    username    TEXT NOT NULL DEFAULT '',
    email       TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, agent_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_access_user
    ON public.agent_access(user_id);

CREATE INDEX IF NOT EXISTS idx_agent_access_agent
    ON public.agent_access(agent_id);

ALTER TABLE public.agent_access ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.agent_access TO anon, authenticated, service_role;

CREATE POLICY "agent_access_select_all"
    ON public.agent_access FOR SELECT USING (true);
CREATE POLICY "agent_access_insert_all"
    ON public.agent_access FOR INSERT WITH CHECK (true);
CREATE POLICY "agent_access_update_all"
    ON public.agent_access FOR UPDATE USING (true) WITH CHECK (true);
CREATE POLICY "agent_access_delete_all"
    ON public.agent_access FOR DELETE USING (true);

NOTIFY pgrst, 'reload schema';
