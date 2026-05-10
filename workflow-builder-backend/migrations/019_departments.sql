-- ============================================================
-- Departments – global department registry + node assignment
-- ============================================================

CREATE TABLE IF NOT EXISTS public.departments (
    id          uuid PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    description text NOT NULL DEFAULT '',
    color       text NOT NULL DEFAULT '#4A90D9',
    icon        text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);

GRANT ALL ON TABLE public.departments TO anon, authenticated, service_role;

ALTER TABLE public.departments ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "departments_select_all" ON public.departments;
CREATE POLICY "departments_select_all"
    ON public.departments FOR SELECT
    USING (true);

DROP POLICY IF EXISTS "departments_insert_all" ON public.departments;
CREATE POLICY "departments_insert_all"
    ON public.departments FOR INSERT
    WITH CHECK (true);

DROP POLICY IF EXISTS "departments_update_all" ON public.departments;
CREATE POLICY "departments_update_all"
    ON public.departments FOR UPDATE
    USING (true)
    WITH CHECK (true);

DROP POLICY IF EXISTS "departments_delete_all" ON public.departments;
CREATE POLICY "departments_delete_all"
    ON public.departments FOR DELETE
    USING (true);

-- Add department_id to nodes table
ALTER TABLE public.nodes
    ADD COLUMN IF NOT EXISTS department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_nodes_department_id ON public.nodes(department_id);

NOTIFY pgrst, 'reload schema';
