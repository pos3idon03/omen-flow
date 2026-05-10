-- Workflow observability: append-only execution activity for runs, nodes, LLMs, and tools.
CREATE TABLE IF NOT EXISTS public.logger_activity (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id       UUID REFERENCES public.workflows(id) ON DELETE CASCADE,
    workflow_name     TEXT NOT NULL DEFAULT '',
    thread_id         TEXT NOT NULL,
    run_id            TEXT NOT NULL DEFAULT '',
    parent_activity_id UUID REFERENCES public.logger_activity(id) ON DELETE SET NULL,
    channel_id        UUID REFERENCES public.trigger_channels(id) ON DELETE SET NULL,
    channel_type      TEXT NOT NULL DEFAULT 'chat',
    source            TEXT NOT NULL DEFAULT 'workflow',
    event_type        TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'info',
    actor_name        TEXT NOT NULL DEFAULT '',
    node_id           UUID REFERENCES public.nodes(id) ON DELETE SET NULL,
    node_name         TEXT NOT NULL DEFAULT '',
    node_type         TEXT NOT NULL DEFAULT '',
    model_name        TEXT NOT NULL DEFAULT '',
    tool_name         TEXT NOT NULL DEFAULT '',
    message_direction TEXT NOT NULL DEFAULT '',
    message_preview   TEXT NOT NULL DEFAULT '',
    prompt_text       TEXT NOT NULL DEFAULT '',
    response_text     TEXT NOT NULL DEFAULT '',
    input_payload     JSONB NOT NULL DEFAULT '{}',
    output_payload    JSONB NOT NULL DEFAULT '{}',
    metadata          JSONB NOT NULL DEFAULT '{}',
    error_payload     JSONB NOT NULL DEFAULT '{}',
    prompt_tokens     INTEGER NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens INTEGER NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    total_tokens      INTEGER NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    total_cost        NUMERIC(12, 6) NOT NULL DEFAULT 0,
    duration_ms       INTEGER,
    started_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at       TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_logger_activity_thread_created
    ON public.logger_activity(thread_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_logger_activity_workflow_created
    ON public.logger_activity(workflow_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_logger_activity_node_created
    ON public.logger_activity(node_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_logger_activity_event_created
    ON public.logger_activity(event_type, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_logger_activity_channel_created
    ON public.logger_activity(channel_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_logger_activity_run
    ON public.logger_activity(run_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_logger_activity_errors
    ON public.logger_activity(created_at DESC)
    WHERE status IN ('error', 'failed');

CREATE INDEX IF NOT EXISTS idx_logger_activity_metadata_gin
    ON public.logger_activity
    USING gin (metadata);

ALTER TABLE public.logger_activity ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.logger_activity TO anon, authenticated, service_role;

CREATE POLICY "logger_activity_select_all"
    ON public.logger_activity FOR SELECT
    USING (true);

CREATE POLICY "logger_activity_insert_all"
    ON public.logger_activity FOR INSERT
    WITH CHECK (true);

CREATE POLICY "logger_activity_update_all"
    ON public.logger_activity FOR UPDATE
    USING (true)
    WITH CHECK (true);

CREATE POLICY "logger_activity_delete_all"
    ON public.logger_activity FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
