-- Remove the Docling toolkit that is no longer deployed.

DELETE FROM public.tools
WHERE source_tool = 'docling_toolkit';

NOTIFY pgrst, 'reload schema';
