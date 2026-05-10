-- Remove the pandoc_toolkit from public.tools.
-- Pandoc document export is now handled by the /export API endpoints
-- instead of being an LLM-callable tool.
DELETE FROM public.tools WHERE source_tool = 'pandoc_toolkit';
