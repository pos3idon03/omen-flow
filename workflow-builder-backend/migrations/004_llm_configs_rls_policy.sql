-- ============================================================
-- Allow full access to the llm_configs table through RLS.
-- The llm_configs table holds shared configuration (not per-user data)
-- so all authenticated and anon roles may read/write freely.
-- ============================================================

ALTER TABLE public.llm_configs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "llm_configs_select_all" ON public.llm_configs;
CREATE POLICY "llm_configs_select_all"
    ON public.llm_configs FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "llm_configs_insert_all" ON public.llm_configs;
CREATE POLICY "llm_configs_insert_all"
    ON public.llm_configs FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "llm_configs_update_all" ON public.llm_configs;
CREATE POLICY "llm_configs_update_all"
    ON public.llm_configs FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "llm_configs_delete_all" ON public.llm_configs;
CREATE POLICY "llm_configs_delete_all"
    ON public.llm_configs FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
