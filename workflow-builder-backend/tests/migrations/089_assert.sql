-- Assertions after 089, on the rows of 089_fixture.py.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  bad text;
BEGIN
  ASSERT (SELECT count(*) FROM public.tools) = 24, 'rows added or lost';
  ASSERT (SELECT count(*) FROM public.texts_089 WHERE old_i <> new_i) = 3, 'all texts changed';

  SELECT string_agg(format('%s / %s', b.name, b.source_tool), E'\n') INTO bad
  FROM public.before_089 b JOIN public.tools t USING (id) LEFT JOIN public.texts_089 x ON x.source_tool = b.source_tool
  WHERE t.instructions IS DISTINCT FROM
        CASE WHEN b.name IN ('untouched', 'no url', 'spaces at the end') THEN x.new_i ELSE b.instructions END
     OR (t.name, t.source_tool, t.url, t.description) IS DISTINCT FROM (b.name, b.source_tool, b.url, b.description);
  ASSERT bad IS NULL, E'wrong after 089:\n' || bad;
END $$;
