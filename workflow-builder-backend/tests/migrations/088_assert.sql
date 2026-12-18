-- Assertions after 088, on the rows of 088_fixture.py.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  bad text;
BEGIN
  ASSERT (SELECT count(*) FROM public.tools) = 8, 'rows added or lost';
  ASSERT (SELECT old_i <> new_i FROM public.texts_088), 'the text changed';

  SELECT string_agg(b.name, ', ') INTO bad
  FROM public.before_088 b JOIN public.tools t USING (id) CROSS JOIN public.texts_088 x
  WHERE t.instructions IS DISTINCT FROM
        CASE WHEN b.name IN ('untouched', 'no url', 'spaces at the end') THEN x.new_i ELSE b.instructions END
     OR (t.name, t.source_tool, t.url, t.description) IS DISTINCT FROM (b.name, b.source_tool, b.url, b.description);
  ASSERT bad IS NULL, 'wrong after 088: ' || bad;
END $$;
