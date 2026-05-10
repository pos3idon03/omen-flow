-- ============================================================
-- Add token refresh health tracking to user_nango_connections
-- ============================================================

ALTER TABLE public.user_nango_connections
    ADD COLUMN IF NOT EXISTS last_token_refresh_at timestamptz,
    ADD COLUMN IF NOT EXISTS last_token_refresh_error text;

NOTIFY pgrst, 'reload schema';
