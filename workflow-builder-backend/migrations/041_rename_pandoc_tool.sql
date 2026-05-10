-- Update Pandoc toolkit description and instructions for the renamed
-- convert_markdown_to_docx tool (docx-only, binary reference doc support).

UPDATE public.tools
SET
    description = 'Convert Markdown content to styled .docx documents using Pandoc in an isolated sandbox.',
    instructions = 'Use convert_markdown_to_docx to create .docx files from markdown content. Optionally provide a reference .docx template filename for styling. After generation, provide a download link with the file-download tools.'
WHERE source_tool = 'pandoc_toolkit';

NOTIFY pgrst, 'reload schema';
