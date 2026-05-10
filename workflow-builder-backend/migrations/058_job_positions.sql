-- ============================================================
-- Job Positions – organizational grouping above workflows/agents
-- ============================================================

CREATE TABLE IF NOT EXISTS public.job_positions (
    id            uuid PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    description   text NOT NULL DEFAULT '',
    department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz
);

CREATE INDEX IF NOT EXISTS idx_job_positions_department_id ON public.job_positions(department_id);

GRANT ALL ON TABLE public.job_positions TO anon, authenticated, service_role;

ALTER TABLE public.job_positions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "job_positions_select_all" ON public.job_positions;
CREATE POLICY "job_positions_select_all"
    ON public.job_positions FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "job_positions_insert_all" ON public.job_positions;
CREATE POLICY "job_positions_insert_all"
    ON public.job_positions FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "job_positions_update_all" ON public.job_positions;
CREATE POLICY "job_positions_update_all"
    ON public.job_positions FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "job_positions_delete_all" ON public.job_positions;
CREATE POLICY "job_positions_delete_all"
    ON public.job_positions FOR DELETE
    USING (true);

-- Junction: job_positions <-> workflows
CREATE TABLE IF NOT EXISTS public.job_position_workflows (
    job_position_id uuid NOT NULL REFERENCES public.job_positions(id) ON DELETE CASCADE,
    workflow_id     uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    PRIMARY KEY (job_position_id, workflow_id)
);

GRANT ALL ON TABLE public.job_position_workflows TO anon, authenticated, service_role;

ALTER TABLE public.job_position_workflows ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "jpw_select_all" ON public.job_position_workflows;
CREATE POLICY "jpw_select_all"
    ON public.job_position_workflows FOR SELECT USING (true);

DROP POLICY IF EXISTS "jpw_insert_all" ON public.job_position_workflows;
CREATE POLICY "jpw_insert_all"
    ON public.job_position_workflows FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "jpw_delete_all" ON public.job_position_workflows;
CREATE POLICY "jpw_delete_all"
    ON public.job_position_workflows FOR DELETE USING (true);

-- Junction: job_positions <-> standalone_agents
CREATE TABLE IF NOT EXISTS public.job_position_agents (
    job_position_id uuid NOT NULL REFERENCES public.job_positions(id) ON DELETE CASCADE,
    agent_id        uuid NOT NULL REFERENCES public.standalone_agents(id) ON DELETE CASCADE,
    PRIMARY KEY (job_position_id, agent_id)
);

GRANT ALL ON TABLE public.job_position_agents TO anon, authenticated, service_role;

ALTER TABLE public.job_position_agents ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "jpa_select_all" ON public.job_position_agents;
CREATE POLICY "jpa_select_all"
    ON public.job_position_agents FOR SELECT USING (true);

DROP POLICY IF EXISTS "jpa_insert_all" ON public.job_position_agents;
CREATE POLICY "jpa_insert_all"
    ON public.job_position_agents FOR INSERT WITH CHECK (true);

DROP POLICY IF EXISTS "jpa_delete_all" ON public.job_position_agents;
CREATE POLICY "jpa_delete_all"
    ON public.job_position_agents FOR DELETE USING (true);

NOTIFY pgrst, 'reload schema';
