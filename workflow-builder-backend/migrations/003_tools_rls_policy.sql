-- ============================================================
-- Allow full access to the tools table through RLS.
-- The tools table holds shared configuration (not per-user data)
-- so all authenticated and anon roles may read/write freely.
-- ============================================================

ALTER TABLE public.tools ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "tools_select_all" ON public.tools;
CREATE POLICY "tools_select_all"
    ON public.tools FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "tools_insert_all" ON public.tools;
CREATE POLICY "tools_insert_all"
    ON public.tools FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "tools_update_all" ON public.tools;
CREATE POLICY "tools_update_all"
    ON public.tools FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "tools_delete_all" ON public.tools;
CREATE POLICY "tools_delete_all"
    ON public.tools FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
