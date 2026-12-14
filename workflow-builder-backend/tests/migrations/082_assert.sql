-- Assertions after 082, on the rows of 082_fixture.py.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  bad text;
BEGIN
  ASSERT (SELECT count(*) FROM public.tools) = 51, 'rows added or lost';

  -- Which text each state must have after it. What is not new is as it was.
  SELECT string_agg(format('%s / %s', b.name, b.source_tool), E'\n') INTO bad
  FROM public.before_082 b
  JOIN public.tools t USING (id)
  LEFT JOIN public.texts_082 x ON x.source_tool = b.source_tool AND b.name NOT LIKE 'custom%'
  WHERE t.description IS DISTINCT FROM
        CASE WHEN b.name IN ('untouched', 'no url', 'spaces at the end', 'edited instructions') THEN x.new_d ELSE b.description END
     OR t.instructions IS DISTINCT FROM
        CASE WHEN b.name IN ('untouched', 'no url', 'spaces at the end', 'edited description') THEN x.new_i ELSE b.instructions END
     OR (t.name, t.source_tool, t.url, t.api_key, t.tool_type, t.transport, t.auth_method)
        IS DISTINCT FROM (b.name, b.source_tool, b.url, b.api_key, b.tool_type, b.transport, b.auth_method);
  ASSERT bad IS NULL, E'wrong after 082:\n' || bad
    || E'\nIf a built-in text was changed after 082, databases still have the one of 082: add a new migration'
    || E'\nthat replaces it, and read the texts of 082 in 082_fixture.py from its commit.';

  ASSERT (SELECT count(*) FROM public.texts_082 WHERE old_d <> new_d AND old_i <> new_i) = 5, 'all texts changed';
END $$;
