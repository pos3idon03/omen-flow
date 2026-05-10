-- ============================================================
-- Per-user Nango connection IDs for OAuth integrations
-- ============================================================

CREATE TABLE IF NOT EXISTS public.user_nango_connections (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             uuid NOT NULL,
    source_tool         text NOT NULL,
    integration_id      text NOT NULL,
    provider_config_key text NOT NULL,
    connection_id       text NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz DEFAULT now(),
    UNIQUE(user_id, source_tool)
);

CREATE INDEX IF NOT EXISTS idx_user_nango_conn_user_id
    ON public.user_nango_connections(user_id);

GRANT ALL ON TABLE public.user_nango_connections TO anon, authenticated, service_role;

NOTIFY pgrst, 'reload schema';
