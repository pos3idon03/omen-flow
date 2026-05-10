-- Global trigger channels: centrally configured bots and email accounts
-- that feed into the routing agent for intelligent workflow dispatch.
CREATE TABLE IF NOT EXISTS public.trigger_channels (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_type     TEXT NOT NULL,
    name             TEXT NOT NULL,
    config           JSONB NOT NULL DEFAULT '{}',
    llm_config_id    UUID REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    is_active        BOOLEAN NOT NULL DEFAULT FALSE,
    event_key        TEXT,
    watch_resource   TEXT,
    watch_expiration TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_trigger_channels_type ON public.trigger_channels(channel_type);
CREATE INDEX IF NOT EXISTS idx_trigger_channels_event_key ON public.trigger_channels(channel_type, event_key);
CREATE INDEX IF NOT EXISTS idx_trigger_channels_active ON public.trigger_channels(is_active) WHERE is_active = TRUE;

GRANT ALL ON TABLE public.trigger_channels TO anon, authenticated, service_role;

NOTIFY pgrst, 'reload schema';
