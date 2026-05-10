-- Pending interrupts: tracks trigger-initiated workflow interrupts awaiting
-- human input so the next message from the same sender resumes the workflow.
CREATE TABLE IF NOT EXISTS public.pending_interrupts (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_id       UUID REFERENCES public.trigger_channels(id) ON DELETE CASCADE,
    channel_type     TEXT NOT NULL,
    workflow_id      TEXT NOT NULL,
    thread_id        TEXT NOT NULL,
    interrupt_prompt TEXT NOT NULL DEFAULT '',
    interrupt_node   TEXT NOT NULL DEFAULT '',
    sender_key       TEXT NOT NULL,
    event_payload    JSONB NOT NULL DEFAULT '{}',
    resolved         BOOLEAN NOT NULL DEFAULT FALSE,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_pending_interrupts_sender
    ON public.pending_interrupts(channel_id, sender_key, resolved);

CREATE INDEX IF NOT EXISTS idx_pending_interrupts_created
    ON public.pending_interrupts(created_at DESC);

ALTER TABLE public.pending_interrupts ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.pending_interrupts TO anon, authenticated, service_role;

-- Permissive RLS policies (shared application data, not per-user)
CREATE POLICY "pending_interrupts_select_all"
    ON public.pending_interrupts FOR SELECT
    USING (true);

CREATE POLICY "pending_interrupts_insert_all"
    ON public.pending_interrupts FOR INSERT
    WITH CHECK (true);

CREATE POLICY "pending_interrupts_update_all"
    ON public.pending_interrupts FOR UPDATE
    USING (true)
    WITH CHECK (true);

CREATE POLICY "pending_interrupts_delete_all"
    ON public.pending_interrupts FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
