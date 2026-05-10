-- ============================================================
-- Per-user OAuth tokens for chat-frontend users
-- ============================================================

CREATE TABLE IF NOT EXISTS public.user_oauth_tokens (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL,
    source_tool text NOT NULL,
    token_data  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz DEFAULT now(),
    UNIQUE(user_id, source_tool)
);

CREATE INDEX IF NOT EXISTS idx_user_oauth_user_id
    ON public.user_oauth_tokens(user_id);

GRANT ALL ON TABLE public.user_oauth_tokens TO anon, authenticated, service_role;

NOTIFY pgrst, 'reload schema';
