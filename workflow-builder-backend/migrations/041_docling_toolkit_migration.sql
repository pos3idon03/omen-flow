-- Ensure Docling toolkit exists as a built-in MCP tool.

INSERT INTO public.tools (
    id,
    name,
    description,
    instructions,
    source_tool,
    url,
    api_key,
    transport,
    tool_type,
    auth_method
)
SELECT
    gen_random_uuid(),
    'Docling Toolkit',
    'Parse documents into structured markdown and extracted elements using Docling MCP.',
    'Use Docling tools to convert complex documents into structured content. Prefer stable URLs, preserve headers/tables/lists, and summarize long extracted output when needed.',
    'docling_toolkit',
    '',
    '',
    'http',
    'mcp',
    'none'
WHERE NOT EXISTS (
    SELECT 1
    FROM public.tools
    WHERE source_tool = 'docling_toolkit'
);

UPDATE public.tools
SET
    name = 'Docling Toolkit',
    description = 'Parse documents into structured markdown and extracted elements using Docling MCP.',
    transport = 'http',
    tool_type = 'mcp',
    auth_method = 'none'
WHERE source_tool = 'docling_toolkit';

NOTIFY pgrst, 'reload schema';
