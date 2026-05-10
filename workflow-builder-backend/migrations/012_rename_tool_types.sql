-- ============================================================
-- Reclassify tool_type values
--   native        -> langchain  (Langchain-loaded tools)
--   native (MCP)  -> mcp        (tools that actually use MCP protocol)
--   google_native -> library    (Gemini-native / provider SDK tools)
-- ============================================================

UPDATE public.tools SET tool_type = 'library'
 WHERE tool_type = 'google_native';

UPDATE public.tools SET tool_type = 'mcp'
 WHERE tool_type = 'native'
   AND source_tool IN ('alphavantage', 'telegram_toolkit', 'excel_toolkit', 'todoist_toolkit');

UPDATE public.tools SET tool_type = 'langchain'
 WHERE tool_type = 'native';

NOTIFY pgrst, 'reload schema';
