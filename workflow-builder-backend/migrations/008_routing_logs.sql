-- Routing logs: records of the routing agent's decisions per incoming message.
CREATE TABLE IF NOT EXISTS public.routing_logs (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_id         UUID REFERENCES public.trigger_channels(id) ON DELETE SET NULL,
    channel_type       TEXT NOT NULL,
    incoming_message   TEXT NOT NULL DEFAULT '',
    sender_info        JSONB NOT NULL DEFAULT '{}',
    matched_workflows  JSONB NOT NULL DEFAULT '[]',
    results            JSONB NOT NULL DEFAULT '[]',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_routing_logs_channel ON public.routing_logs(channel_id);
CREATE INDEX IF NOT EXISTS idx_routing_logs_created ON public.routing_logs(created_at DESC);

GRANT ALL ON TABLE public.routing_logs TO anon, authenticated, service_role;

NOTIFY pgrst, 'reload schema';
