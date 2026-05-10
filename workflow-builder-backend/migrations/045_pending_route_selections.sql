-- Pending route selection / attachment summary (channel liaison HITL)
CREATE TABLE IF NOT EXISTS public.pending_route_selections (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_id      uuid NOT NULL REFERENCES public.trigger_channels(id) ON DELETE CASCADE,
    channel_type    text NOT NULL,
    sender_key      text NOT NULL,
    state           text NOT NULL,
    payload         jsonb NOT NULL DEFAULT '{}',
    resolved        boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz
);

CREATE INDEX IF NOT EXISTS idx_pending_route_selections_active
    ON public.pending_route_selections (channel_id, sender_key)
    WHERE resolved = false;

GRANT ALL ON TABLE public.pending_route_selections TO anon, authenticated, service_role;

NOTIFY pgrst, 'reload schema';
