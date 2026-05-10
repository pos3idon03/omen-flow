-- Operational roles: reusable approval role types with assigned members.

CREATE TABLE IF NOT EXISTS public.operational_roles (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT UNIQUE NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.operational_role_members (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id    UUID NOT NULL REFERENCES public.operational_roles(id) ON DELETE CASCADE,
    user_id    UUID NOT NULL,
    username   TEXT NOT NULL DEFAULT '',
    email      TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (role_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_operational_role_members_role
    ON public.operational_role_members(role_id);

ALTER TABLE public.operational_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.operational_role_members ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.operational_roles TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.operational_role_members TO anon, authenticated, service_role;

-- Permissive RLS policies (shared application data)
CREATE POLICY "operational_roles_select_all"
    ON public.operational_roles FOR SELECT USING (true);
CREATE POLICY "operational_roles_insert_all"
    ON public.operational_roles FOR INSERT WITH CHECK (true);
CREATE POLICY "operational_roles_update_all"
    ON public.operational_roles FOR UPDATE USING (true) WITH CHECK (true);
CREATE POLICY "operational_roles_delete_all"
    ON public.operational_roles FOR DELETE USING (true);

CREATE POLICY "operational_role_members_select_all"
    ON public.operational_role_members FOR SELECT USING (true);
CREATE POLICY "operational_role_members_insert_all"
    ON public.operational_role_members FOR INSERT WITH CHECK (true);
CREATE POLICY "operational_role_members_update_all"
    ON public.operational_role_members FOR UPDATE USING (true) WITH CHECK (true);
CREATE POLICY "operational_role_members_delete_all"
    ON public.operational_role_members FOR DELETE USING (true);

NOTIFY pgrst, 'reload schema';
