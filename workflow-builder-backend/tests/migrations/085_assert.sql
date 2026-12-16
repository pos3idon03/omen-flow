-- Assertions after 085, on the rows of 085_fixture.sql.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  bad text;
  new_value boolean;
BEGIN
  ASSERT (SELECT count(*) FROM public.tools) = 8, 'rows added or lost';
  SELECT string_agg(name, E'\n') INTO bad FROM public.tools WHERE deep_agents <> (name LIKE 'on:%');
  ASSERT bad IS NULL, E'wrong after 085:\n' || bad;

  ASSERT (SELECT data_type = 'boolean' AND is_nullable = 'NO' AND column_default = 'false'
          FROM information_schema.columns
          WHERE table_schema = 'public' AND table_name = 'tools' AND column_name = 'deep_agents'), 'column wrong';

  INSERT INTO public.tools (id, name, source_tool, url) VALUES (gen_random_uuid(), 'new', 'searxng_search', '')
  RETURNING deep_agents INTO new_value;
  ASSERT new_value = false, 'a new row is not off';
  DELETE FROM public.tools WHERE name = 'new';
END $$;
