-- How to reach the MCP server of a tool: 'http' (streamable HTTP) and 'sse' use url and
-- headers; 'stdio' is a command with args and env that the runner service starts.
-- command is NULL for a tool that is not started by a command. env and headers hold a
-- JSON object encrypted by the backend, '' for none: the database cannot read them.
--
-- 'grpc' could be chosen before but always ran as http, so such rows become 'http'.
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks tools until it is done; the table has one row per tool, so only for a moment.
ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS command text,
    ADD COLUMN IF NOT EXISTS args    jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS env     text NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS headers text NOT NULL DEFAULT '';

UPDATE public.tools SET transport = 'http' WHERE transport NOT IN ('http', 'sse', 'stdio');

ALTER TABLE public.tools
    DROP CONSTRAINT IF EXISTS tools_transport_check,
    ADD CONSTRAINT tools_transport_check CHECK (transport IN ('http', 'sse', 'stdio'));

NOTIFY pgrst, 'reload schema';
