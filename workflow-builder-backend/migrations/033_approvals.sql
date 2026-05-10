-- Approvals: tracks approval requests created when workflows hit an approval interrupt.

CREATE TABLE IF NOT EXISTS public.approvals (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id          TEXT NOT NULL,
    workflow_name        TEXT NOT NULL DEFAULT '',
    thread_id            TEXT NOT NULL,
    node_name            TEXT NOT NULL DEFAULT '',
    title                TEXT NOT NULL DEFAULT '',
    description          TEXT NOT NULL DEFAULT '',
    status               TEXT NOT NULL DEFAULT 'pending',
    operational_role_id  UUID REFERENCES public.operational_roles(id) ON DELETE SET NULL,
    requested_by         UUID,
    resolved_by          UUID,
    resolved_at          TIMESTAMPTZ,
    interrupt_data       JSONB NOT NULL DEFAULT '{}',
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_approvals_status
    ON public.approvals(status);

CREATE INDEX IF NOT EXISTS idx_approvals_role
    ON public.approvals(operational_role_id);

CREATE INDEX IF NOT EXISTS idx_approvals_requested_by
    ON public.approvals(requested_by);

CREATE INDEX IF NOT EXISTS idx_approvals_created
    ON public.approvals(created_at DESC);

ALTER TABLE public.approvals ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.approvals TO anon, authenticated, service_role;

CREATE POLICY "approvals_select_all"
    ON public.approvals FOR SELECT USING (true);
CREATE POLICY "approvals_insert_all"
    ON public.approvals FOR INSERT WITH CHECK (true);
CREATE POLICY "approvals_update_all"
    ON public.approvals FOR UPDATE USING (true) WITH CHECK (true);
CREATE POLICY "approvals_delete_all"
    ON public.approvals FOR DELETE USING (true);

NOTIFY pgrst, 'reload schema';
