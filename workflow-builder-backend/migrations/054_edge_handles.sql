-- Add source_handle and target_handle columns to edges table
-- to persist user-chosen connection handles for flexible edge routing.
ALTER TABLE public.edges ADD COLUMN IF NOT EXISTS source_handle text;
ALTER TABLE public.edges ADD COLUMN IF NOT EXISTS target_handle text;

NOTIFY pgrst, 'reload schema';
