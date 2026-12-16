-- Per tool: may a deep agent be given it for a single step of a plan? New tools may
-- not, unless the one who adds them says so; the built-in ones that exist now may.
-- Safe to repeat, also without an outer transaction: the values are set only together
-- with the new column, so a tool that somebody switched off later stays off.
--
-- Only rows without an address are built-in. One with an address is a server that
-- somebody added, also when it names a built-in source_tool, and stays off.
--
-- deployment/scripts/schema_backend.sql holds the same block: with a plain ADD COLUMN
-- there, a hosted database would get the column without the values.
-- Locks tools until it is done; the table has one row per tool, so only for a moment.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'tools' AND column_name = 'deep_agents'
  ) THEN
    ALTER TABLE public.tools ADD COLUMN deep_agents boolean NOT NULL DEFAULT false;
    UPDATE public.tools SET deep_agents = true
    WHERE btrim(COALESCE(source_tool, '')) <> '' AND btrim(COALESCE(url, '')) = '';
  END IF;
END $$;

NOTIFY pgrst, 'reload schema';
