-- ============================================================
-- Prompts Library – reusable prompt templates
-- ============================================================

CREATE TABLE IF NOT EXISTS public.prompts (
    id          uuid PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    role        text NOT NULL DEFAULT '',
    context     text NOT NULL DEFAULT '',
    task        text NOT NULL DEFAULT '',
    constraints text NOT NULL DEFAULT '',
    structure   text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);

GRANT ALL ON TABLE public.prompts TO anon, authenticated, service_role;

ALTER TABLE public.prompts ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "prompts_select_all" ON public.prompts;
CREATE POLICY "prompts_select_all"
    ON public.prompts FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "prompts_insert_all" ON public.prompts;
CREATE POLICY "prompts_insert_all"
    ON public.prompts FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "prompts_update_all" ON public.prompts;
CREATE POLICY "prompts_update_all"
    ON public.prompts FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "prompts_delete_all" ON public.prompts;
CREATE POLICY "prompts_delete_all"
    ON public.prompts FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
