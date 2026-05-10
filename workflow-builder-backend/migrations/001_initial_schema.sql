-- ============================================================
-- Workflow Builder – Initial Schema
-- Creates all tables required by the backend API.
-- ============================================================

-- 1. workflows
CREATE TABLE IF NOT EXISTS public.workflows (
    id          uuid PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    state       jsonb NOT NULL DEFAULT '{}',
    memory      jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz
);

-- 2. nodes
CREATE TABLE IF NOT EXISTS public.nodes (
    id          uuid PRIMARY KEY,
    workflow_id uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    node_type   text NOT NULL,
    name        text NOT NULL,
    description text NOT NULL DEFAULT '',
    config      jsonb NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_nodes_workflow_id ON public.nodes(workflow_id);

-- 3. edges
CREATE TABLE IF NOT EXISTS public.edges (
    id          uuid PRIMARY KEY,
    workflow_id uuid NOT NULL REFERENCES public.workflows(id) ON DELETE CASCADE,
    source_id   uuid NOT NULL REFERENCES public.nodes(id) ON DELETE CASCADE,
    target_id   uuid NOT NULL REFERENCES public.nodes(id) ON DELETE CASCADE,
    condition   text
);

CREATE INDEX IF NOT EXISTS idx_edges_workflow_id ON public.edges(workflow_id);
CREATE INDEX IF NOT EXISTS idx_edges_source_id   ON public.edges(source_id);
CREATE INDEX IF NOT EXISTS idx_edges_target_id   ON public.edges(target_id);

-- 4. llm_configs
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

-- 5. tools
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

-- Grant access to Supabase roles
GRANT ALL ON TABLE public.workflows   TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.nodes       TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.edges       TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.llm_configs TO anon, authenticated, service_role;
GRANT ALL ON TABLE public.tools       TO anon, authenticated, service_role;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
