-- ============================================================
-- Add tool_type column to tools table
-- Supports "mcp" (default, existing behaviour) and "native"
-- (built-in tools like Tavily that don't use an MCP server).
-- ============================================================

ALTER TABLE public.tools
    ADD COLUMN IF NOT EXISTS tool_type text NOT NULL DEFAULT 'mcp';

NOTIFY pgrst, 'reload schema';
