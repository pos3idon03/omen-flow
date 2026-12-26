-- ============================================================
-- Workflow Builder Backend – Consolidated Schema (public)
-- Idempotent: safe to run on fresh or existing databases.
-- Tables are ordered to respect foreign-key dependencies.
-- ============================================================

-- Extension: pgvector
CREATE EXTENSION IF NOT EXISTS vector;

-- ============================================================
-- 1. Core tables
-- ============================================================

-- 1a. workflows
CREATE TABLE IF NOT EXISTS public.workflows (
    id              uuid PRIMARY KEY,
    name            text NOT NULL,
    description     text NOT NULL DEFAULT '',
    state           jsonb NOT NULL DEFAULT '{}',
    memory          jsonb NOT NULL DEFAULT '{}',
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz
);
ALTER TABLE public.workflows ADD COLUMN IF NOT EXISTS pii_guard_config jsonb;

-- 1b. departments
CREATE TABLE IF NOT EXISTS public.departments (
    id          uuid PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    description text NOT NULL DEFAULT '',
    color       text NOT NULL DEFAULT '#4A90D9',
    icon        text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);

-- 1c. nodes
CREATE TABLE IF NOT EXISTS public.nodes (
    id            uuid PRIMARY KEY,
    workflow_id   uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    node_type     text NOT NULL,
    name          text NOT NULL,
    description   text NOT NULL DEFAULT '',
    config        jsonb NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.nodes ADD COLUMN IF NOT EXISTS department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_nodes_workflow_id   ON public.nodes(workflow_id);
CREATE INDEX IF NOT EXISTS idx_nodes_department_id ON public.nodes(department_id);

-- 1d. edges
CREATE TABLE IF NOT EXISTS public.edges (
    id          uuid PRIMARY KEY,
    workflow_id uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    source_id   uuid NOT NULL REFERENCES public.nodes(id) ON DELETE CASCADE,
    target_id   uuid NOT NULL REFERENCES public.nodes(id) ON DELETE CASCADE,
    condition   text
);
ALTER TABLE public.edges ADD COLUMN IF NOT EXISTS source_handle text;
ALTER TABLE public.edges ADD COLUMN IF NOT EXISTS target_handle text;

CREATE INDEX IF NOT EXISTS idx_edges_workflow_id ON public.edges(workflow_id);
CREATE INDEX IF NOT EXISTS idx_edges_source_id   ON public.edges(source_id);
CREATE INDEX IF NOT EXISTS idx_edges_target_id   ON public.edges(target_id);

-- 1e. llm_configs
CREATE TABLE IF NOT EXISTS public.llm_configs (
    id           uuid PRIMARY KEY,
    vendor_name  text NOT NULL,
    name         text NOT NULL,
    type         text NOT NULL DEFAULT 'read_only',
    status       text NOT NULL DEFAULT 'production',
    api_key      text DEFAULT '',
    max_tokens   integer NOT NULL DEFAULT 4096,
    temperature  double precision NOT NULL DEFAULT 0.0,
    created_at   timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.llm_configs ADD COLUMN IF NOT EXISTS base_url text;
ALTER TABLE public.llm_configs ADD COLUMN IF NOT EXISTS notes text;

-- 1f. tools
CREATE TABLE IF NOT EXISTS public.tools (
    id           uuid PRIMARY KEY,
    name         text NOT NULL,
    description  text NOT NULL DEFAULT '',
    instructions text NOT NULL DEFAULT '',
    source_tool  text,
    url          text,
    api_key      text DEFAULT '',
    transport    text NOT NULL DEFAULT 'http'
);
ALTER TABLE public.tools ADD COLUMN IF NOT EXISTS auth_method text;
ALTER TABLE public.tools ADD COLUMN IF NOT EXISTS tool_type text NOT NULL DEFAULT 'mcp';
-- Not a plain ADD COLUMN, so that existing built-in tools get it: migrations/085_tools_deep_agents.sql
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'tools' AND column_name = 'deep_agents'
  ) THEN
    ALTER TABLE public.tools ADD COLUMN deep_agents boolean NOT NULL DEFAULT false;
    UPDATE public.tools SET deep_agents = true
    WHERE btrim(COALESCE(source_tool, '')) <> '' AND btrim(COALESCE(url, '')) = '';
  END IF;
END $$;
-- The connection of an MCP server: migrations/087_tool_connections.sql
ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS command text,
    ADD COLUMN IF NOT EXISTS args    jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS env     text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS headers text NOT NULL DEFAULT '';

UPDATE public.tools SET transport = 'http' WHERE transport NOT IN ('http', 'sse', 'stdio');

ALTER TABLE public.tools
    DROP CONSTRAINT IF EXISTS tools_transport_check,
    ADD CONSTRAINT tools_transport_check CHECK (transport IN ('http', 'sse', 'stdio'));
-- OAuth for MCP servers, one connection per person and tool: migrations/091_mcp_oauth.sql
ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS oauth_client_id     text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS oauth_client_secret text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS oauth_scopes        text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS oauth_client        text NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS public.tool_oauth_connections (
    tool_id    uuid NOT NULL REFERENCES public.tools(id) ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    tokens     text NOT NULL,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tool_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_tool_oauth_connections_user_id
    ON public.tool_oauth_connections(user_id);

-- 1g. prompts
CREATE TABLE IF NOT EXISTS public.prompts (
    id          uuid PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    role        text NOT NULL DEFAULT '',
    context     text NOT NULL DEFAULT '',
    task        text NOT NULL DEFAULT '',
    constraints text NOT NULL DEFAULT '',
    structure   text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);
ALTER TABLE public.prompts ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'user';
ALTER TABLE public.prompts ADD COLUMN IF NOT EXISTS examples text NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_prompts_source ON public.prompts(source);

-- 1h. skills (migration 091)
CREATE TABLE IF NOT EXISTS public.skills (
    id          uuid PRIMARY KEY,
    name        text NOT NULL CONSTRAINT skills_name_key UNIQUE,
    description text NOT NULL,
    body        text NOT NULL DEFAULT '',
    header      jsonb NOT NULL DEFAULT '{}',
    files       jsonb NOT NULL DEFAULT '{}',
    has_scripts boolean NOT NULL DEFAULT false,
    source      text NOT NULL CONSTRAINT skills_source_check CHECK (source IN ('editor', 'upload', 'github')),
    source_url  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);

-- Only the backend reads and writes skills: it reaches the database as service_role, which bypasses RLS.
-- The default privileges of the local database grant anon and authenticated everything on a new table,
-- so take that back, as 080 does. RLS without policies is the second lock.
ALTER TABLE public.skills ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.skills FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.skills TO service_role;

-- ============================================================
-- 2. Chat tables
-- ============================================================

-- 2a. chat_conversations
CREATE TABLE IF NOT EXISTS public.chat_conversations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title       text NOT NULL DEFAULT 'New Chat',
    mode        text NOT NULL CHECK (mode IN ('manual', 'auto')),
    workflow_id text,
    thread_id   text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.chat_conversations ADD COLUMN IF NOT EXISTS user_id text;

CREATE INDEX IF NOT EXISTS idx_chat_conversations_user_id ON public.chat_conversations(user_id);

-- 2b. chat_messages
CREATE TABLE IF NOT EXISTS public.chat_messages (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    chat_id        uuid NOT NULL REFERENCES public.chat_conversations(id) ON DELETE CASCADE,
    query          text NOT NULL,
    response       text NOT NULL DEFAULT '',
    order_number   integer NOT NULL,
    workflow_name  text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (chat_id, order_number)
);
ALTER TABLE public.chat_messages ADD COLUMN IF NOT EXISTS message_type text NOT NULL DEFAULT 'exchange';
ALTER TABLE public.chat_messages ADD COLUMN IF NOT EXISTS metadata jsonb DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_chat_messages_chat_id_order
    ON public.chat_messages (chat_id, order_number DESC);

-- ============================================================
-- 3. Trigger tables
-- ============================================================

-- 3a. trigger_channels
CREATE TABLE IF NOT EXISTS public.trigger_channels (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_type     TEXT NOT NULL,
    name             TEXT NOT NULL,
    config           JSONB NOT NULL DEFAULT '{}',
    llm_config_id    UUID REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    is_active        BOOLEAN NOT NULL DEFAULT FALSE,
    event_key        TEXT,
    watch_resource   TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ,
    user_id          UUID REFERENCES auth.users(id)  -- owner of a personal bot; NULL = shared
);

CREATE INDEX IF NOT EXISTS idx_trigger_channels_type      ON public.trigger_channels(channel_type);
CREATE INDEX IF NOT EXISTS idx_trigger_channels_event_key ON public.trigger_channels(channel_type, event_key);
CREATE INDEX IF NOT EXISTS idx_trigger_channels_active    ON public.trigger_channels(is_active) WHERE is_active = TRUE;

-- 3c. routing_logs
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

-- ============================================================
-- 4. RAG tables
-- ============================================================

-- 4a. rag_stores
CREATE TABLE IF NOT EXISTS public.rag_stores (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name           VARCHAR(255) NOT NULL,
    description    TEXT DEFAULT '',
    status         VARCHAR(50) DEFAULT 'draft',
    config         JSONB DEFAULT '{}',
    neo4j_database VARCHAR(255),
    document_count INT DEFAULT 0,
    triple_count   INT DEFAULT 0,
    error_message  TEXT,
    created_at     TIMESTAMPTZ DEFAULT now(),
    updated_at     TIMESTAMPTZ DEFAULT now()
);

-- 4b. rag_documents
CREATE TABLE IF NOT EXISTS public.rag_documents (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES public.rag_stores(id) ON DELETE CASCADE,
    filename     VARCHAR(500) NOT NULL,
    file_type    VARCHAR(50),
    file_size    BIGINT,
    storage_path VARCHAR(1000),
    status       VARCHAR(50) DEFAULT 'uploaded',
    chunk_count  INT DEFAULT 0,
    created_at   TIMESTAMPTZ DEFAULT now()
);

-- 4c. rag_embeddings (vector column has no fixed dimension)
CREATE TABLE IF NOT EXISTS public.rag_embeddings (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES public.rag_stores(id) ON DELETE CASCADE,
    document_id  UUID REFERENCES public.rag_documents(id) ON DELETE CASCADE,
    chunk_text   TEXT NOT NULL,
    chunk_index  INT,
    embedding    vector,
    metadata     JSONB DEFAULT '{}',
    created_at   TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE public.rag_embeddings ADD COLUMN IF NOT EXISTS chunk_tsv tsvector;
ALTER TABLE public.rag_embeddings ADD COLUMN IF NOT EXISTS thread_id text;

CREATE INDEX IF NOT EXISTS rag_embeddings_tsv_idx
    ON public.rag_embeddings USING gin (chunk_tsv);
CREATE INDEX IF NOT EXISTS rag_embeddings_thread_id_idx
    ON public.rag_embeddings (thread_id)
    WHERE thread_id IS NOT NULL;

-- Auto-populate tsvector on insert/update
CREATE OR REPLACE FUNCTION rag_embeddings_tsv_trigger() RETURNS trigger AS $$
BEGIN
    NEW.chunk_tsv := to_tsvector('english', coalesce(NEW.chunk_text, ''));
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_rag_embeddings_tsv ON public.rag_embeddings;
CREATE TRIGGER trg_rag_embeddings_tsv
    BEFORE INSERT OR UPDATE OF chunk_text ON public.rag_embeddings
    FOR EACH ROW
    EXECUTE FUNCTION rag_embeddings_tsv_trigger();

-- RPC: keyword search over rag_embeddings
-- The version without filter_thread_id, or PostgREST cannot choose: migrations/093_one_keyword_search.sql
DROP FUNCTION IF EXISTS public.keyword_search_rag_embeddings(text, integer, uuid);
CREATE OR REPLACE FUNCTION public.keyword_search_rag_embeddings(
    query_text TEXT,
    match_count INT DEFAULT 10,
    filter_store_id UUID DEFAULT NULL,
    filter_thread_id TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    chunk_text TEXT,
    chunk_index INT,
    metadata JSONB,
    rank FLOAT
)
LANGUAGE plpgsql
AS $$
DECLARE
    any_word tsquery;  -- NULL without words, which matches nothing
BEGIN
    -- The cast to text quotes a word as tsquery reads it. Of a long text, the 100 distinct words
    -- nearest to its start or end, where the question stands: the time grows with their number.
    SELECT string_agg(array_to_tsvector(ARRAY[w.lexeme])::text, ' | ')::tsquery INTO any_word
    FROM (
        SELECT l.lexeme
        FROM unnest(to_tsvector('english', query_text)) l
        ORDER BY LEAST(l.positions[1],
                       max(l.positions[cardinality(l.positions)]) OVER () - l.positions[cardinality(l.positions)])
        LIMIT 100
    ) w;

    RETURN QUERY
    SELECT
        e.id,
        e.chunk_text,
        e.chunk_index,
        e.metadata,
        ts_rank(e.chunk_tsv, any_word)::FLOAT AS rank
    FROM public.rag_embeddings e
    WHERE
        (filter_store_id IS NULL OR e.rag_store_id = filter_store_id)
        AND (filter_thread_id IS NULL OR e.thread_id = filter_thread_id)
        AND e.chunk_tsv @@ any_word
    ORDER BY rank DESC, e.id
    LIMIT match_count;
END;
$$;

-- ============================================================
-- 5. RAG evaluation tables
-- ============================================================

-- 5a. rag_ground_truth_questions
CREATE TABLE IF NOT EXISTS public.rag_ground_truth_questions (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES public.rag_stores(id) ON DELETE CASCADE,
    question     TEXT NOT NULL,
    expected_answer TEXT NOT NULL,
    created_at   TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS relevant_chunk_ids TEXT[] DEFAULT '{}';
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS category TEXT DEFAULT 'general';
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS is_synthetic BOOLEAN DEFAULT false;
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS source_chunk_ids TEXT[] DEFAULT '{}';
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS generation_model TEXT;
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'approved';
ALTER TABLE public.rag_ground_truth_questions ADD COLUMN IF NOT EXISTS difficulty TEXT DEFAULT 'medium';

CREATE INDEX IF NOT EXISTS idx_gt_questions_store_status
    ON public.rag_ground_truth_questions(rag_store_id, status);

-- 5b. rag_evaluation_results
CREATE TABLE IF NOT EXISTS public.rag_evaluation_results (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rag_store_id UUID REFERENCES public.rag_stores(id) ON DELETE CASCADE,
    results      JSONB NOT NULL DEFAULT '[]',
    summary      JSONB NOT NULL DEFAULT '{}',
    created_at   TIMESTAMPTZ DEFAULT now()
);
ALTER TABLE public.rag_evaluation_results ADD COLUMN IF NOT EXISTS run_label TEXT;
ALTER TABLE public.rag_evaluation_results ADD COLUMN IF NOT EXISTS config_snapshot JSONB DEFAULT '{}';
ALTER TABLE public.rag_evaluation_results ADD COLUMN IF NOT EXISTS is_baseline BOOLEAN DEFAULT false;
ALTER TABLE public.rag_evaluation_results ADD COLUMN IF NOT EXISTS regression_alerts JSONB DEFAULT '[]';

CREATE INDEX IF NOT EXISTS idx_eval_results_store_baseline
    ON public.rag_evaluation_results(rag_store_id, is_baseline);

-- ============================================================
-- 6. Scheduling
-- ============================================================

CREATE TABLE IF NOT EXISTS public.workflow_schedules (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id     uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    enabled         boolean NOT NULL DEFAULT true,
    interval_preset text NOT NULL,
    cron_expression text,
    start_at        timestamptz NOT NULL,
    end_at          timestamptz,
    next_run_at     timestamptz NOT NULL,
    last_run_at     timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz,
    UNIQUE(workflow_id)
);
ALTER TABLE public.workflow_schedules ADD COLUMN IF NOT EXISTS prompt text NOT NULL DEFAULT '';
ALTER TABLE public.workflow_schedules ADD COLUMN IF NOT EXISTS created_by text;
-- The workflow as the schedule was saved, for one with an OAuth tool: migrations/091_mcp_oauth.sql
ALTER TABLE public.workflow_schedules ADD COLUMN IF NOT EXISTS workflow_fingerprint text NOT NULL DEFAULT '';

-- ============================================================
-- 7. System settings
-- ============================================================

CREATE TABLE IF NOT EXISTS public.system_settings (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    primary_llm_config_id   uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    secondary_llm_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    tertiary_llm_config_id  uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    soul_north_star         text,
    soul_entity_profile     text,
    soul_voice_tone_style   text,
    soul_operational_logic  text,
    soul_cultural_values    text,
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.system_settings ADD COLUMN IF NOT EXISTS primary_embedding_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL;
ALTER TABLE public.system_settings ADD COLUMN IF NOT EXISTS secondary_embedding_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL;
ALTER TABLE public.system_settings ADD COLUMN IF NOT EXISTS primary_decision_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL;
ALTER TABLE public.system_settings ADD COLUMN IF NOT EXISTS secondary_decision_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL;
ALTER TABLE public.system_settings ADD COLUMN IF NOT EXISTS decision_confidence_threshold double precision NOT NULL DEFAULT 0.6
    CHECK (decision_confidence_threshold BETWEEN 0 AND 1);

-- ============================================================
-- 8. Standalone agents
-- ============================================================

CREATE TABLE IF NOT EXISTS public.standalone_agents (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL,
    description   text NOT NULL DEFAULT '',
    config        jsonb NOT NULL DEFAULT '{}',
    department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz
);

ALTER TABLE public.standalone_agents
    ADD COLUMN IF NOT EXISTS needs_approval boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS draft          jsonb,
    ADD COLUMN IF NOT EXISTS draft_revision text;

COMMENT ON COLUMN public.standalone_agents.draft IS
    'The saved change that no run uses yet: name, description and config, who changed them, and whether it waits for approval.';
COMMENT ON COLUMN public.standalone_agents.draft_revision IS
    'Another one after every change of the texts or the config of the draft, so that nothing is approved that was not seen.';

CREATE INDEX IF NOT EXISTS idx_standalone_agents_created
    ON public.standalone_agents(created_at DESC);

CREATE TABLE IF NOT EXISTS public.agent_chat_history (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    agent_id    uuid NOT NULL REFERENCES public.standalone_agents(id) ON DELETE CASCADE,
    thread_id   text NOT NULL,
    role        text NOT NULL,
    content     text NOT NULL DEFAULT '',
    tool_calls  jsonb NOT NULL DEFAULT '[]',
    attachments jsonb NOT NULL DEFAULT '[]',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_chat_agent_thread
    ON public.agent_chat_history(agent_id, thread_id, created_at);

-- ============================================================
-- 9. Agent planner
-- ============================================================

CREATE TABLE IF NOT EXISTS public.agent_planner_conversations (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text,
    title      text NOT NULL DEFAULT 'New Planner Chat',
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_planner_conversations_user_id
    ON public.agent_planner_conversations (user_id);

CREATE TABLE IF NOT EXISTS public.agent_planner_messages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES public.agent_planner_conversations(id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    message_type    text NOT NULL DEFAULT 'message',
    metadata        jsonb DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_planner_messages_conversation_id
    ON public.agent_planner_messages (conversation_id, created_at ASC);

-- ============================================================
-- 10. Operational roles & approvals
-- ============================================================

CREATE TABLE IF NOT EXISTS public.operational_roles (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT UNIQUE NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.operational_role_members (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id    UUID NOT NULL REFERENCES public.operational_roles(id) ON DELETE CASCADE,
    user_id    UUID NOT NULL,
    username   TEXT NOT NULL DEFAULT '',
    email      TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (role_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_operational_role_members_role
    ON public.operational_role_members(role_id);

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
ALTER TABLE public.approvals ADD COLUMN IF NOT EXISTS feedback text;
ALTER TABLE public.approvals ADD COLUMN IF NOT EXISTS metadata jsonb DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_approvals_status       ON public.approvals(status);
CREATE INDEX IF NOT EXISTS idx_approvals_role         ON public.approvals(operational_role_id);
CREATE INDEX IF NOT EXISTS idx_approvals_requested_by ON public.approvals(requested_by);
CREATE INDEX IF NOT EXISTS idx_approvals_created      ON public.approvals(created_at DESC);
-- Which search each of these serves: migrations/081_approval_indexes.sql
CREATE INDEX IF NOT EXISTS idx_approvals_thread       ON public.approvals(thread_id);
CREATE INDEX IF NOT EXISTS idx_approvals_plan_run     ON public.approvals((metadata->>'plan_run_id')) WHERE metadata->>'plan_run_id' IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_approvals_resolved     ON public.approvals(resolved_at);
CREATE INDEX IF NOT EXISTS idx_approvals_not_resumed  ON public.approvals(resolved_at)
    WHERE status IN ('approved', 'rejected') AND metadata->>'resume_started_at' IS NULL AND metadata->>'resume_given_up_at' IS NULL;
-- Deadline of a request: migrations/096_approval_expiry.sql
ALTER TABLE public.approvals ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
COMMENT ON COLUMN public.approvals.expires_at IS 'When a request that is still pending expires. NULL: never.';
CREATE INDEX IF NOT EXISTS idx_approvals_expiring     ON public.approvals(expires_at, id) WHERE status = 'pending' AND expires_at IS NOT NULL;

-- ============================================================
-- 11. Logger activity
-- ============================================================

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
ALTER TABLE public.logger_activity ADD COLUMN IF NOT EXISTS prompt_tokens_cost NUMERIC(12,6) DEFAULT 0;
ALTER TABLE public.logger_activity ADD COLUMN IF NOT EXISTS completion_tokens_cost NUMERIC(12,6) DEFAULT 0;
-- Tokens from the provider's cache: migrations/092_cached_prompt_tokens.sql
ALTER TABLE public.logger_activity
    ADD COLUMN IF NOT EXISTS cached_prompt_tokens integer NOT NULL DEFAULT 0
        CONSTRAINT logger_activity_cached_prompt_tokens_check CHECK (cached_prompt_tokens >= 0);
COMMENT ON COLUMN public.logger_activity.cached_prompt_tokens IS
    'Input tokens that came from the provider''s cache. A subset of prompt_tokens: never add the two.';

CREATE INDEX IF NOT EXISTS idx_logger_activity_thread_created   ON public.logger_activity(thread_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logger_activity_workflow_created  ON public.logger_activity(workflow_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logger_activity_node_created      ON public.logger_activity(node_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logger_activity_event_created     ON public.logger_activity(event_type, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logger_activity_channel_created   ON public.logger_activity(channel_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logger_activity_run               ON public.logger_activity(run_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logger_activity_errors            ON public.logger_activity(created_at DESC) WHERE status IN ('error', 'failed');
CREATE INDEX IF NOT EXISTS idx_logger_activity_metadata_gin      ON public.logger_activity USING gin (metadata);

-- ============================================================
-- 12. LLM vendors
-- ============================================================

CREATE TABLE IF NOT EXISTS public.llm_vendors (
    id                               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vendor_name                      TEXT NOT NULL,
    model_name                       TEXT NOT NULL,
    input_cost_per_million_tokens    NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (input_cost_per_million_tokens >= 0),
    output_cost_per_million_tokens   NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (output_cost_per_million_tokens >= 0),
    created_at                       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Price of tokens from the provider's cache: migrations/092_cached_prompt_tokens.sql
ALTER TABLE public.llm_vendors
    ADD COLUMN IF NOT EXISTS cached_input_cost_per_million_tokens numeric(12, 6)
        CONSTRAINT llm_vendors_cached_input_cost_per_million_tokens_check CHECK (cached_input_cost_per_million_tokens >= 0);
COMMENT ON COLUMN public.llm_vendors.cached_input_cost_per_million_tokens IS
    'Price of input tokens from the provider''s cache. NULL: not known, charge input_cost_per_million_tokens. 0: free.';

-- Kind of model, and price per image or second: migrations/094_llm_vendor_modality.sql
ALTER TABLE public.llm_vendors
    ADD COLUMN IF NOT EXISTS modality text
        CONSTRAINT llm_vendors_modality_check
        CHECK (modality IN ('chat', 'image', 'video', 'embedding', 'audio', 'ocr', 'decision')),
    ALTER COLUMN modality SET DEFAULT 'chat', -- for new rows only
    ADD COLUMN IF NOT EXISTS price_per_unit numeric(12, 6)
        CONSTRAINT llm_vendors_price_per_unit_check CHECK (price_per_unit >= 0);

WITH configs AS (
    SELECT lower(btrim(vendor_name)) AS vendor, lower(btrim(name)) AS model,
           CASE WHEN type = 'image_generation' THEN 'image'
                WHEN type IN ('video', 'embedding', 'audio', 'ocr', 'decision') THEN type
                ELSE 'chat' END AS modality
    FROM public.llm_configs
), entries AS (
    SELECT id, lower(btrim(vendor_name)) AS vendor, lower(btrim(model_name)) AS model
    FROM public.llm_vendors
    WHERE modality IS NULL
), found AS (
    SELECT e.id, CASE WHEN e.vendor = 'typesafe' THEN 'decision' -- it has no other models
                      WHEN count(DISTINCT c.modality) = 1 THEN min(c.modality) ELSE 'chat' END AS modality
    FROM entries e
    LEFT JOIN configs c ON c.vendor = e.vendor
        -- Either may be saved as "openai/gpt-4o".
        AND (c.model IN (e.model, e.vendor || '/' || e.model) OR e.model = c.vendor || '/' || c.model)
    GROUP BY e.id, e.vendor
)
UPDATE public.llm_vendors v SET modality = found.modality FROM found WHERE found.id = v.id;

ALTER TABLE public.llm_vendors ALTER COLUMN modality SET NOT NULL;

COMMENT ON COLUMN public.llm_vendors.modality IS
    'What the model makes. It decides which types an LLM config of this model can have.';
COMMENT ON COLUMN public.llm_vendors.price_per_unit IS
    'USD per image (modality image) or per second (video), for a vendor that publishes no price. NULL: not known. 0: free.';

CREATE UNIQUE INDEX IF NOT EXISTS idx_llm_vendors_vendor_model ON public.llm_vendors(vendor_name, model_name);
CREATE INDEX IF NOT EXISTS idx_llm_vendors_created             ON public.llm_vendors(created_at DESC);

-- ============================================================
-- 13. Document templates
-- ============================================================

CREATE TABLE IF NOT EXISTS public.document_templates (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL,
    category      text NOT NULL CHECK (category IN (
                    'presentation', 'newsletter', 'spreadsheet', 'report', 'other'
                  )),
    file_type     text NOT NULL,
    file_size     bigint NOT NULL DEFAULT 0,
    storage_path  text NOT NULL,
    description   text DEFAULT '',
    tags          text[] DEFAULT '{}',
    is_default    boolean NOT NULL DEFAULT false,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.document_templates ADD COLUMN IF NOT EXISTS markdown_content text DEFAULT '';
-- Images, logos and color palettes: migrations/099_template_artifacts.sql
ALTER TABLE public.document_templates
    ADD COLUMN IF NOT EXISTS colors jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS width  integer,
    ADD COLUMN IF NOT EXISTS height integer,
    DROP CONSTRAINT IF EXISTS document_templates_category_check,
    ADD CONSTRAINT document_templates_category_check CHECK (category IN (
        'presentation', 'newsletter', 'spreadsheet', 'report', 'other', 'image', 'logo', 'palette')),
    -- strict: else a color inside a second array counts as one
    DROP CONSTRAINT IF EXISTS document_templates_colors_check,
    ADD CONSTRAINT document_templates_colors_check CHECK (CASE
        WHEN category <> 'palette' THEN colors = '[]'
        WHEN jsonb_typeof(colors) <> 'array' THEN false
        ELSE jsonb_array_length(colors) BETWEEN 1 AND 12
            AND jsonb_array_length(colors) = jsonb_array_length(jsonb_path_query_array(colors,
                'strict $[*] ? (@.name like_regex "\\S" && @.hex like_regex "^#[0-9A-Fa-f]{6}$")'))
        END),
    DROP CONSTRAINT IF EXISTS document_templates_file_check,
    ADD CONSTRAINT document_templates_file_check CHECK (
        (category = 'palette') = (storage_path = '') AND (category = 'palette') = (file_type = '')) NOT VALID,
    DROP CONSTRAINT IF EXISTS document_templates_dimensions_check,
    ADD CONSTRAINT document_templates_dimensions_check CHECK (num_nulls(width, height) = 2
        OR (category IN ('image', 'logo') AND num_nulls(width, height) = 0 AND width > 0 AND height > 0));

COMMENT ON COLUMN public.document_templates.colors IS
    'Of a palette: 1 to 12 of {"name": "Red", "hex": "#DC1C2E"}. [] for all others.';
COMMENT ON COLUMN public.document_templates.width IS
    'Pixels, of an image or logo, together with height. NULL: not known, or not a picture.';

CREATE INDEX IF NOT EXISTS idx_document_templates_category ON public.document_templates(category);

-- ============================================================
-- 14. Pending interrupts
-- ============================================================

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

CREATE INDEX IF NOT EXISTS idx_pending_interrupts_sender  ON public.pending_interrupts(channel_id, sender_key, resolved);
CREATE INDEX IF NOT EXISTS idx_pending_interrupts_created ON public.pending_interrupts(created_at DESC);

-- ============================================================
-- 15. Pending route selections
-- ============================================================

CREATE TABLE IF NOT EXISTS public.pending_route_selections (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_id   uuid NOT NULL REFERENCES public.trigger_channels(id) ON DELETE CASCADE,
    channel_type text NOT NULL,
    sender_key   text NOT NULL,
    state        text NOT NULL,
    payload      jsonb NOT NULL DEFAULT '{}',
    resolved     boolean NOT NULL DEFAULT false,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz
);

CREATE INDEX IF NOT EXISTS idx_pending_route_selections_active
    ON public.pending_route_selections (channel_id, sender_key)
    WHERE resolved = false;

-- Run origins: which channel/sender started a thread
CREATE TABLE IF NOT EXISTS public.run_origins (
    thread_id     text PRIMARY KEY,
    workflow_id   uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    channel_id    uuid NOT NULL REFERENCES public.trigger_channels(id) ON DELETE CASCADE,
    channel_type  text NOT NULL,
    sender_key    text NOT NULL,
    event_payload jsonb NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_run_origins_workflow ON public.run_origins(workflow_id);
CREATE INDEX IF NOT EXISTS idx_run_origins_channel  ON public.run_origins(channel_id);

-- ============================================================
-- 16. Evaluations
-- ============================================================

CREATE TABLE IF NOT EXISTS public.evaluations (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id     TEXT NOT NULL,
    workflow_id   TEXT NOT NULL,
    trace_id      TEXT,
    overall_score NUMERIC(3,2),
    dimensions    JSONB DEFAULT '[]',
    path_taken    JSONB DEFAULT '[]',
    status        TEXT NOT NULL DEFAULT 'pending',
    created_at    TIMESTAMPTZ DEFAULT now(),
    completed_at  TIMESTAMPTZ
);
ALTER TABLE public.evaluations ADD COLUMN IF NOT EXISTS user_message TEXT;
ALTER TABLE public.evaluations ADD COLUMN IF NOT EXISTS final_response TEXT;
ALTER TABLE public.evaluations ADD COLUMN IF NOT EXISTS workflow_name TEXT;

CREATE INDEX IF NOT EXISTS idx_evaluations_thread_id ON public.evaluations(thread_id);
CREATE INDEX IF NOT EXISTS idx_evaluations_status    ON public.evaluations(status);

-- ============================================================
-- 17. Workflow accuracy
-- ============================================================

CREATE TABLE IF NOT EXISTS public.workflow_golden_scenarios (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id     UUID NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    input_message   TEXT NOT NULL,
    expected_output TEXT NOT NULL,
    tags            JSONB NOT NULL DEFAULT '[]',
    status          TEXT NOT NULL DEFAULT 'approved',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.workflow_golden_scenarios ADD COLUMN IF NOT EXISTS input_attachments JSONB NOT NULL DEFAULT '[]';
ALTER TABLE public.workflow_golden_scenarios ADD COLUMN IF NOT EXISTS expected_output_attachments JSONB NOT NULL DEFAULT '[]';

CREATE INDEX IF NOT EXISTS idx_golden_scenarios_workflow ON public.workflow_golden_scenarios(workflow_id);

CREATE TABLE IF NOT EXISTS public.workflow_accuracy_runs (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workflow_id      UUID NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    status           TEXT NOT NULL DEFAULT 'pending',
    total_scenarios  INT NOT NULL DEFAULT 0,
    passed           INT NOT NULL DEFAULT 0,
    failed           INT NOT NULL DEFAULT 0,
    overall_score    NUMERIC(5, 2),
    results          JSONB NOT NULL DEFAULT '[]',
    summary          JSONB NOT NULL DEFAULT '{}',
    run_label        TEXT,
    is_baseline      BOOLEAN NOT NULL DEFAULT FALSE,
    started_at       TIMESTAMPTZ,
    completed_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_accuracy_runs_workflow ON public.workflow_accuracy_runs(workflow_id);

-- ============================================================
-- 19. Job positions
-- ============================================================

CREATE TABLE IF NOT EXISTS public.job_positions (
    id            uuid PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    description   text NOT NULL DEFAULT '',
    department_id uuid REFERENCES public.departments(id) ON DELETE SET NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz
);

CREATE INDEX IF NOT EXISTS idx_job_positions_department_id ON public.job_positions(department_id);

CREATE TABLE IF NOT EXISTS public.job_position_workflows (
    job_position_id uuid NOT NULL REFERENCES public.job_positions(id) ON DELETE CASCADE,
    workflow_id     uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    PRIMARY KEY (job_position_id, workflow_id)
);

CREATE TABLE IF NOT EXISTS public.job_position_agents (
    job_position_id uuid NOT NULL REFERENCES public.job_positions(id) ON DELETE CASCADE,
    agent_id        uuid NOT NULL REFERENCES public.standalone_agents(id) ON DELETE CASCADE,
    PRIMARY KEY (job_position_id, agent_id)
);

-- ============================================================
-- 20. Workflow memories
-- ============================================================

CREATE TABLE IF NOT EXISTS public.workflow_memories (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           TEXT NOT NULL,
    workflow_id      UUID NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    memory_type      TEXT NOT NULL CHECK (memory_type IN (
        'lesson', 'tool_pattern', 'plan_outcome', 'domain_insight'
    )),
    scope            TEXT NOT NULL DEFAULT 'workflow' CHECK (scope IN ('workflow', 'org')),
    content          TEXT NOT NULL,
    embedding        VECTOR,
    source_thread_id TEXT,
    access_count     INT NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.workflow_memories ADD COLUMN IF NOT EXISTS pinned boolean NOT NULL DEFAULT false;
ALTER TABLE public.workflow_memories ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'auto';

CREATE INDEX IF NOT EXISTS workflow_memories_workflow_idx  ON public.workflow_memories(workflow_id);
CREATE INDEX IF NOT EXISTS workflow_memories_org_scope_idx ON public.workflow_memories(org_id, scope);

-- RPC: cosine similarity search against workflow memories
CREATE OR REPLACE FUNCTION match_workflow_memories(
    query_embedding VECTOR,
    match_count INT DEFAULT 5,
    filter_workflow_id UUID DEFAULT NULL,
    filter_org_id TEXT DEFAULT NULL
)
RETURNS TABLE (
    id UUID,
    org_id TEXT,
    workflow_id UUID,
    memory_type TEXT,
    scope TEXT,
    content TEXT,
    source_thread_id TEXT,
    access_count INT,
    similarity FLOAT
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT
        m.id,
        m.org_id,
        m.workflow_id,
        m.memory_type,
        m.scope,
        m.content,
        m.source_thread_id,
        m.access_count,
        (1 - (m.embedding <=> query_embedding))::FLOAT AS similarity
    FROM workflow_memories m
    WHERE
        m.embedding IS NOT NULL
        AND (
            (filter_workflow_id IS NOT NULL AND m.workflow_id = filter_workflow_id)
            OR (filter_org_id IS NOT NULL AND m.scope = 'org' AND m.org_id = filter_org_id)
        )
    ORDER BY m.embedding <=> query_embedding
    LIMIT match_count;
END;
$$;

-- RPC: atomically increment a memory's access_count
CREATE OR REPLACE FUNCTION bump_memory_access(mid UUID)
RETURNS VOID
LANGUAGE sql
AS $$
    UPDATE workflow_memories
    SET access_count = access_count + 1,
        updated_at = now()
    WHERE id = mid;
$$;

-- ============================================================
-- 21. Video jobs: migrations/095_video_jobs.sql
-- ============================================================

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

-- ============================================================
-- 22. Workflow planner: migrations/097_workflow_planner_conversations.sql
-- ============================================================

CREATE TABLE IF NOT EXISTS public.workflow_planner_conversations (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    text,
    title      text NOT NULL DEFAULT 'New Planner Chat',
    created_at timestamptz NOT NULL DEFAULT now()
);

-- The conversations of a person: WHERE user_id = <id> ORDER BY created_at DESC.
CREATE INDEX IF NOT EXISTS idx_workflow_planner_conversations_user_id
    ON public.workflow_planner_conversations (user_id);

CREATE TABLE IF NOT EXISTS public.workflow_planner_messages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES public.workflow_planner_conversations(id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    message_type    text NOT NULL DEFAULT 'message',
    metadata        jsonb DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

-- The messages of a conversation in order, and deleting them with it.
CREATE INDEX IF NOT EXISTS idx_workflow_planner_messages_conversation_id
    ON public.workflow_planner_messages (conversation_id, created_at ASC);

-- Only the backend reads and writes these: as service_role, which bypasses RLS. The default privileges of
-- the local database grant anon and authenticated everything on a new table, so take that back, as 080 does.
ALTER TABLE public.workflow_planner_conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_planner_messages ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.workflow_planner_conversations, public.workflow_planner_messages
    FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.workflow_planner_conversations, public.workflow_planner_messages TO service_role;

-- Connected apps through Composio: migrations/100_connected_apps.sql
ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS composio_toolkit        text,
    ADD COLUMN IF NOT EXISTS composio_auth_config_id text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS composio_actions        jsonb NOT NULL DEFAULT '[]'::jsonb;

-- Each app is there once.
CREATE UNIQUE INDEX IF NOT EXISTS tools_composio_toolkit_key
    ON public.tools (composio_toolkit) WHERE composio_toolkit IS NOT NULL;

ALTER TABLE public.system_settings
    ADD COLUMN IF NOT EXISTS composio_logs       text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS composio_logs_by    text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS composio_logs_at    timestamptz,
    ADD COLUMN IF NOT EXISTS composio_checked_at timestamptz;

CREATE TABLE IF NOT EXISTS public.composio_connections (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tool_id              uuid NOT NULL REFERENCES public.tools(id) ON DELETE CASCADE,
    user_id              uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    connected_account_id text NOT NULL,
    account_label        text NOT NULL DEFAULT '',
    status               text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'expired')),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT composio_connections_tool_id_user_id_key UNIQUE (tool_id, user_id)
);

-- "My accounts", and deleting a person. The unique key serves the lookup by tool and person.
CREATE INDEX IF NOT EXISTS idx_composio_connections_user_id ON public.composio_connections (user_id);

CREATE TABLE IF NOT EXISTS public.composio_removals (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    connected_account_id text NOT NULL,
    attempts             integer NOT NULL DEFAULT 0,
    next_try_at          timestamptz NOT NULL DEFAULT now(),
    created_at           timestamptz NOT NULL DEFAULT now()
);

-- What is due: WHERE next_try_at <= now() ORDER BY next_try_at.
CREATE INDEX IF NOT EXISTS idx_composio_removals_next_try_at ON public.composio_removals (next_try_at);

-- SECURITY DEFINER: a person is deleted by the service of the accounts, whose database user may not write here.
CREATE OR REPLACE FUNCTION public.keep_composio_removal() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    INSERT INTO public.composio_removals (connected_account_id) VALUES (OLD.connected_account_id);
    RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION public.keep_composio_removal() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS keep_composio_removal ON public.composio_connections;
CREATE TRIGGER keep_composio_removal AFTER DELETE ON public.composio_connections
    FOR EACH ROW EXECUTE FUNCTION public.keep_composio_removal();

-- deploy/db/migrate.sh drops the foreign keys to auth.users, so there the connections of a deleted person need this.
CREATE OR REPLACE FUNCTION public.forget_composio_connections() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    DELETE FROM public.composio_connections WHERE user_id = OLD.id;
    RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION public.forget_composio_connections() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS forget_composio_connections ON auth.users;
CREATE TRIGGER forget_composio_connections AFTER DELETE ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.forget_composio_connections();

-- Only the backend reads and writes these: as service_role, which bypasses RLS. The default privileges of
-- the local database grant anon and authenticated everything on a new table, so take that back, as 080 does.
ALTER TABLE public.composio_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.composio_removals ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.composio_connections, public.composio_removals FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.composio_connections, public.composio_removals TO service_role;

-- Connected apps that an admin has added: migrations/101_added_apps.sql
-- listed is for showing only: what an agent may do is always read from actions.
CREATE TABLE IF NOT EXISTS public.composio_added_apps (
    tool_id    uuid PRIMARY KEY REFERENCES public.tools(id) ON DELETE CASCADE,
    version    text NOT NULL CHECK (version <> ''),
    actions    jsonb NOT NULL,
    listed     jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT composio_added_apps_actions_check CHECK (jsonb_typeof(actions) = 'array'),
    -- Also refuses an action without a kind.
    CONSTRAINT composio_added_apps_kind_check CHECK (
        NOT jsonb_path_exists(actions, '$[*] ? (!(@.kind == "reads" || @.kind == "always_asks"))')),
    -- CASE, because jsonb_array_length fails with another error on what is not a list.
    CONSTRAINT composio_added_apps_listed_check CHECK (
        CASE WHEN jsonb_typeof(actions) = 'array' AND jsonb_typeof(listed) = 'array'
             THEN jsonb_array_length(listed) = jsonb_array_length(actions) ELSE false END),
    CONSTRAINT composio_added_apps_listed_kind_check CHECK (
        NOT jsonb_path_exists(listed, '$[*] ? (!(@.kind == "reads" || @.kind == "always_asks"))'))
);

-- Only the backend reads and writes this, as service_role: see 100.
ALTER TABLE public.composio_added_apps ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.composio_added_apps FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.composio_added_apps TO service_role;

-- The workflow a conversation is about: migrations/098_workflow_planner_workflow_id.sql
ALTER TABLE public.workflow_planner_conversations
    ADD COLUMN IF NOT EXISTS workflow_id uuid REFERENCES public.workflows(id) ON DELETE CASCADE;

COMMENT ON COLUMN public.workflow_planner_conversations.workflow_id IS
    'The saved workflow this conversation is about, and is deleted with. NULL: about a new workflow.';

-- Deleting a workflow: WHERE workflow_id = <id>. Holds only the conversations about a saved workflow.
-- The lists of a person, WHERE user_id = <id> AND workflow_id = <id> (or IS NULL) ORDER BY created_at DESC,
-- need no index of their own: the one on user_id leaves some hundred rows to filter and sort.
CREATE INDEX IF NOT EXISTS idx_workflow_planner_conversations_workflow_id
    ON public.workflow_planner_conversations (workflow_id)
    WHERE workflow_id IS NOT NULL;

-- ============================================================
-- GRANTS
-- ============================================================

GRANT ALL ON TABLE public.workflows              TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.nodes                  TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.edges                  TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.llm_configs            TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.tools                  TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.prompts                TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.chat_conversations     TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.chat_messages          TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.trigger_channels       TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.routing_logs           TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.rag_stores             TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.rag_documents          TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.rag_embeddings         TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.rag_ground_truth_questions TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.rag_evaluation_results TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.system_settings        TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.standalone_agents      TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.agent_chat_history     TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.operational_roles      TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.operational_role_members TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.approvals              TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.logger_activity        TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.llm_vendors            TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.document_templates     TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.pending_interrupts     TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.pending_route_selections TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.run_origins            TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.evaluations            TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.workflow_golden_scenarios TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.workflow_accuracy_runs TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.job_positions          TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.job_position_workflows TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.job_position_agents    TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.workflow_memories       TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.workflow_schedules     TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.departments            TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.agent_planner_conversations TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.agent_planner_messages TO anon, authenticated, service_role;

-- ============================================================
-- ROW LEVEL SECURITY
-- All policies are permissive (shared application data).
-- Uses DROP IF EXISTS + CREATE to be idempotent.
-- ============================================================

-- Enable RLS on ALL tables
ALTER TABLE public.workflows                ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.departments              ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.nodes                    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.edges                    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.llm_configs              ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tools                    ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.prompts                  ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chat_conversations       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chat_messages            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.trigger_channels         ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.routing_logs             ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rag_stores               ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rag_documents            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rag_embeddings           ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rag_ground_truth_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rag_evaluation_results   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_schedules       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.system_settings          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.standalone_agents        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_chat_history       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_planner_conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.agent_planner_messages   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.operational_roles        ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.operational_role_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.approvals                ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.logger_activity          ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.llm_vendors              ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_templates       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pending_interrupts       ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.pending_route_selections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.run_origins              ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evaluations              ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_golden_scenarios ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_accuracy_runs   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.job_positions            ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.job_position_workflows   ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.job_position_agents      ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.workflow_memories        ENABLE ROW LEVEL SECURITY;

-- Clean up legacy "Allow all access to ..." FOR ALL policies
-- (replaced with per-operation policies below for consistency)
DO $$
DECLARE
    tbl TEXT;
    tables TEXT[] := ARRAY[
        'rag_stores', 'rag_documents', 'rag_embeddings',
        'rag_ground_truth_questions', 'rag_evaluation_results',
        'workflow_memories'
    ];
BEGIN
    FOREACH tbl IN ARRAY tables
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS "Allow all access to %s" ON public.%I', tbl, tbl);
    END LOOP;
END$$;

-- Standard permissive CRUD policies for all tables
-- (Using DROP IF EXISTS + CREATE for idempotency)
DO $$
DECLARE
    tbl TEXT;
    tables TEXT[] := ARRAY[
        'workflows', 'departments', 'nodes', 'edges', 'llm_configs', 'tools', 'prompts',
        'chat_conversations', 'chat_messages',
        'trigger_channels', 'routing_logs',
        'rag_stores', 'rag_documents', 'rag_embeddings',
        'rag_ground_truth_questions', 'rag_evaluation_results',
        'workflow_schedules', 'system_settings',
        'standalone_agents', 'agent_chat_history',
        'agent_planner_conversations', 'agent_planner_messages',
        'operational_roles', 'operational_role_members', 'approvals',
        'logger_activity', 'llm_vendors', 'document_templates',
        'pending_interrupts', 'pending_route_selections', 'run_origins',
        'evaluations', 'workflow_golden_scenarios', 'workflow_accuracy_runs',
        'job_positions', 'workflow_memories'
    ];
BEGIN
    FOREACH tbl IN ARRAY tables
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS "%s_select_all" ON public.%I', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_select_all" ON public.%I FOR SELECT USING (true)', tbl, tbl);

        EXECUTE format('DROP POLICY IF EXISTS "%s_insert_all" ON public.%I', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_insert_all" ON public.%I FOR INSERT WITH CHECK (true)', tbl, tbl);

        EXECUTE format('DROP POLICY IF EXISTS "%s_update_all" ON public.%I', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_update_all" ON public.%I FOR UPDATE USING (true) WITH CHECK (true)', tbl, tbl);

        EXECUTE format('DROP POLICY IF EXISTS "%s_delete_all" ON public.%I', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_delete_all" ON public.%I FOR DELETE USING (true)', tbl, tbl);
    END LOOP;
END$$;

-- Junction tables: SELECT, INSERT, DELETE only (no UPDATE needed)
DO $$
DECLARE
    tbl TEXT;
    prefix TEXT;
    pairs TEXT[][] := ARRAY[
        ARRAY['job_position_workflows', 'jpw'],
        ARRAY['job_position_agents', 'jpa']
    ];
    pair TEXT[];
BEGIN
    FOREACH pair SLICE 1 IN ARRAY pairs
    LOOP
        tbl := pair[1];
        prefix := pair[2];

        EXECUTE format('DROP POLICY IF EXISTS "%s_select_all" ON public.%I', prefix, tbl);
        EXECUTE format('CREATE POLICY "%s_select_all" ON public.%I FOR SELECT USING (true)', prefix, tbl);

        EXECUTE format('DROP POLICY IF EXISTS "%s_insert_all" ON public.%I', prefix, tbl);
        EXECUTE format('CREATE POLICY "%s_insert_all" ON public.%I FOR INSERT WITH CHECK (true)', prefix, tbl);

        EXECUTE format('DROP POLICY IF EXISTS "%s_delete_all" ON public.%I', prefix, tbl);
        EXECUTE format('CREATE POLICY "%s_delete_all" ON public.%I FOR DELETE USING (true)', prefix, tbl);
    END LOOP;
END$$;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
