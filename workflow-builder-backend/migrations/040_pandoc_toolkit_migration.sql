-- Remove legacy Office MCP toolkits and ensure Pandoc toolkit exists.

DELETE FROM public.tools
WHERE source_tool IN ('excel_toolkit', 'powerpoint_toolkit');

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
    'Pandoc Toolkit',
    'Generate styled documents from Markdown using Pandoc in an isolated sandbox.',
    'Use pandoc_create_document to create docx/odt/pdf from markdown content. Optionally provide a reference document and metadata YAML. After generation, provide a download link with the file-download tools.',
    'pandoc_toolkit',
    '',
    '',
    'http',
    'langchain',
    'none'
WHERE NOT EXISTS (
    SELECT 1
    FROM public.tools
    WHERE source_tool = 'pandoc_toolkit'
);

NOTIFY pgrst, 'reload schema';
