-- Videos that were ordered from a provider. An order takes minutes and costs money, so it is a row
-- before it is sent: a restart neither loses it nor pays for it twice. id is also the
-- Idempotency-Key of the order. The API key is never stored here, nor a text of the provider.
--
-- Whoever holds the lease works on the row. The finisher takes one whose lease is over:
--   UPDATE ... SET lease_until = <later> WHERE id = <id> AND NOT told AND lease_until < now()
-- and a holder renews its own with WHERE lease_until = <the value it wrote>. No row back: it is another's.
--
-- request holds what the person wrote, so the CHECK lets it stay only while the job is open.
-- told can only be true of a job that is over, so NOT told is all that is left to do, and what the index holds.
-- thread_id has no foreign key: threads live in other stores, and the backend deletes the rows with them.
-- user_id is text, as in conversation_owners: the id from the sign-in token is not always a uuid.
-- A deleted workflow leaves the row: its video is paid for, and the conversation still waits for it.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks no table that is in use, but for a moment workflows, for the foreign key.
-- To undo: DROP TABLE public.video_jobs; what is being made then is lost, but still charged.
CREATE TABLE IF NOT EXISTS public.video_jobs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id       text NOT NULL,
    workflow_id     uuid REFERENCES public.workflows(id) ON DELETE SET NULL,
    user_id         text,
    caller          jsonb NOT NULL DEFAULT '{}',
    vendor_name     text NOT NULL,
    model_name      text NOT NULL,
    base_url        text,
    key_fingerprint text,
    request         jsonb,
    provider_job_id text,
    polling_url     text,
    status          text NOT NULL DEFAULT 'ordering'
        CONSTRAINT video_jobs_status_check CHECK (status IN ('ordering', 'making', 'stored', 'failed', 'lost')),
    reason          text,
    storage_path    text,
    cost_usd        numeric(12, 6) CONSTRAINT video_jobs_cost_usd_check CHECK (cost_usd >= 0),
    cost_counted    boolean NOT NULL DEFAULT false,
    lease_until     timestamptz NOT NULL,
    told            boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT video_jobs_request_check CHECK ((status IN ('ordering', 'making')) = (request IS NOT NULL)),
    CONSTRAINT video_jobs_making_check CHECK (status <> 'making' OR provider_job_id IS NOT NULL),
    CONSTRAINT video_jobs_stored_check CHECK (status <> 'stored' OR storage_path IS NOT NULL),
    CONSTRAINT video_jobs_told_check CHECK (NOT told OR status IN ('stored', 'failed', 'lost'))
);

-- The finisher: WHERE NOT told AND lease_until < now() ORDER BY lease_until.
CREATE INDEX IF NOT EXISTS idx_video_jobs_open ON public.video_jobs(lease_until) WHERE NOT told;
-- Deleting the rows of a conversation.
CREATE INDEX IF NOT EXISTS idx_video_jobs_thread ON public.video_jobs(thread_id);
-- Deleting a workflow, which looks for its rows here.
CREATE INDEX IF NOT EXISTS idx_video_jobs_workflow ON public.video_jobs(workflow_id);

COMMENT ON COLUMN public.video_jobs.user_id IS 'Who asked. NULL: nobody, as for a schedule or a shared bot.';
COMMENT ON COLUMN public.video_jobs.caller IS
    'Who asked, as in logger_activity (source, actor_name, node_name, node_type, workflow_name), and where the result goes: Caller in video_jobs.py.';
COMMENT ON COLUMN public.video_jobs.base_url IS 'Address of the LLM config, to find its key again. NULL: the vendor''s own.';
COMMENT ON COLUMN public.video_jobs.key_fingerprint IS
    'Beginning of a SHA-256 of the key of the order: with another key the same order would be a new one, and paid again.';
COMMENT ON COLUMN public.video_jobs.request IS
    'Exact body of the order, to send it again with the same key. NULL as soon as the job is over.';
COMMENT ON COLUMN public.video_jobs.provider_job_id IS 'NULL: the provider has not confirmed the order.';
COMMENT ON COLUMN public.video_jobs.polling_url IS 'As the provider gave it: check the address before a key goes there.';
COMMENT ON COLUMN public.video_jobs.reason IS 'Why there is no video, in our own words. NULL: there is one, or not yet.';
COMMENT ON COLUMN public.video_jobs.cost_usd IS 'What was charged. NULL: not known. 0: nothing.';
COMMENT ON COLUMN public.video_jobs.cost_counted IS 'Whether the cost is in logger_activity.';
COMMENT ON COLUMN public.video_jobs.told IS 'Whether the person has got the result.';

-- Only the backend reads and writes these: as service_role, which bypasses RLS. The default privileges of
-- the local database grant anon and authenticated everything on a new table, so take that back, as 080 does.
ALTER TABLE public.video_jobs ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.video_jobs FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.video_jobs TO service_role;

NOTIFY pgrst, 'reload schema';
