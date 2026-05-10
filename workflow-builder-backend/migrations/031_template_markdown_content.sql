-- Add markdown_content column to store extracted Markdown from template files.
-- Content is extracted once at upload time using MarkItDown.

ALTER TABLE public.document_templates
    ADD COLUMN IF NOT EXISTS markdown_content text DEFAULT '';

NOTIFY pgrst, 'reload schema';
