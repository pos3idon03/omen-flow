-- Remove Nango, per-user OAuth and the unused integrations; add run_origins.
-- Every statement is safe to repeat and the file needs no outer transaction:
-- migrate.sh wraps it in one, run-migrations.sh runs it statement by statement.
--
-- Foreign keys that point at the rows deleted below:
--   triggers.tool_id            -> tools(id), NO ACTION: table is dropped first
--   workflow_memories.tool_id   -> tools(id), SET NULL: tool-scoped memories of
--                                  removed tools are deleted explicitly (they
--                                  would become unreachable orphans)
--   edges.source_id/target_id   -> nodes(id), CASCADE: edges of removed nodes go
--   logger_activity.node_id/channel_id, routing_logs.channel_id: SET NULL, so
--                                  the activity and routing logs keep their rows
--   pending_interrupts / pending_route_selections.channel_id: CASCADE (transient)
-- No CHECK constraint limits trigger_channels.channel_type or the node
-- trigger_service, so 'slack' needs no constraint change.

-- 1. Old per-workflow trigger path and per-user credentials.
DROP TABLE IF EXISTS public.triggers;
DROP TABLE IF EXISTS public.user_nango_connections;
DROP TABLE IF EXISTS public.user_oauth_tokens;

-- 2. Tools of removed sources. NULL source_tool (and so custom MCP) never matches.
-- No temp table: this file must also work without an outer transaction
-- (deployment/scripts/run-migrations.sh), where it would vanish between
-- statements. Memories go first: once the tools are gone they cannot be found.
DELETE FROM public.workflow_memories
WHERE scope = 'tool'
  AND tool_id IN (
    SELECT id FROM public.tools
    WHERE tool_type = 'nango'
       OR source_tool LIKE 'nango\_%\_toolkit' ESCAPE '\'
       OR source_tool IN (
            'mydata_toolkit', 'playwright_toolkit', 'firecrawl_toolkit',
            'skyvern_toolkit', 'browser_use_toolkit', 'yahoo_finance_toolkit',
            'meta_ads_toolkit', 'alphavantage', 'stripe_toolkit', 'todoist_toolkit',
            'slidespeak_toolkit', 'canva_toolkit', 'alai_toolkit',
            'mermaid_chart_toolkit', 'semgrep_toolkit', 'openweathermap',
            'tavily_search', 'linkedin_toolkit'
       )
  );

DELETE FROM public.tools
WHERE tool_type = 'nango'
   OR source_tool LIKE 'nango\_%\_toolkit' ESCAPE '\'
   OR source_tool IN (
        'mydata_toolkit', 'playwright_toolkit', 'firecrawl_toolkit',
        'skyvern_toolkit', 'browser_use_toolkit', 'yahoo_finance_toolkit',
        'meta_ads_toolkit', 'alphavantage', 'stripe_toolkit', 'todoist_toolkit',
        'slidespeak_toolkit', 'canva_toolkit', 'alai_toolkit',
        'mermaid_chart_toolkit', 'semgrep_toolkit', 'openweathermap',
        'tavily_search', 'linkedin_toolkit'
   );

-- 3. Channels of removed services (pending_* rows cascade; logs keep rows).
DELETE FROM public.trigger_channels
WHERE channel_type IN ('gmail', 'outlook', 'whatsapp', 'google_calendar');

-- 4. Telegram: tokens were stored in plaintext; drop them, bot is reconnected by hand.
UPDATE public.trigger_channels
SET config = config - 'bot_token',
    is_active = false,
    updated_at = now()
WHERE channel_type = 'telegram';

-- Nothing reads trigger_channels.watch_expiration any more (watch_resource stays).
ALTER TABLE public.trigger_channels DROP COLUMN IF EXISTS watch_expiration;

-- 5. Trigger nodes of removed services (edges cascade).
DELETE FROM public.nodes
WHERE node_type = 'trigger'
  AND config->>'trigger_service' IN ('gmail', 'outlook', 'whatsapp', 'google_calendar');

-- 6. Every workflow keeps a Chat trigger (same insert as 046).
INSERT INTO public.nodes (id, workflow_id, node_type, name, description, config, created_at)
SELECT gen_random_uuid(),
       w.id,
       'trigger',
       'Chat',
       'Routes requests from in-app chat (workflows liaison)',
       '{"trigger_service": "chat"}'::jsonb,
       now()
FROM public.workflows w
WHERE NOT EXISTS (
    SELECT 1
    FROM public.nodes n
    WHERE n.workflow_id = w.id
      AND n.node_type = 'trigger'
      AND COALESCE(n.config->>'trigger_service', '') = 'chat'
);

-- 7. run_origins: which channel/sender started a thread.
-- thread_id is the natural key. workflow_id and channel_id cascade: an origin
-- is meaningless without either. The channel_id index serves the cascade delete.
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

ALTER TABLE public.run_origins ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.run_origins TO anon, authenticated, service_role;

DROP POLICY IF EXISTS "run_origins_select_all" ON public.run_origins;
CREATE POLICY "run_origins_select_all" ON public.run_origins FOR SELECT USING (true);
DROP POLICY IF EXISTS "run_origins_insert_all" ON public.run_origins;
CREATE POLICY "run_origins_insert_all" ON public.run_origins FOR INSERT WITH CHECK (true);
DROP POLICY IF EXISTS "run_origins_update_all" ON public.run_origins;
CREATE POLICY "run_origins_update_all" ON public.run_origins FOR UPDATE USING (true) WITH CHECK (true);
DROP POLICY IF EXISTS "run_origins_delete_all" ON public.run_origins;
CREATE POLICY "run_origins_delete_all" ON public.run_origins FOR DELETE USING (true);

NOTIFY pgrst, 'reload schema';
