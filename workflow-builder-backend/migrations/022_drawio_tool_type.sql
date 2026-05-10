-- ============================================================
-- Ensure drawio_toolkit is classified as MCP tool type
-- ============================================================

UPDATE public.tools SET tool_type = 'mcp'
 WHERE source_tool = 'drawio_toolkit'
   AND tool_type != 'mcp';

NOTIFY pgrst, 'reload schema';
