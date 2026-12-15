-- Assertions after 084, on the rows of 084_fixture.sql.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  bad text;
BEGIN
  SELECT string_agg(format('%s %s: %s', b.kind, b.name, r.config), E'\n') INTO bad
  FROM public.before_084 b LEFT JOIN public.rows_084 r USING (kind, id)
  WHERE r.config IS DISTINCT FROM CASE WHEN b.name LIKE 'gone:%' THEN b.config - 'llm_config' ELSE b.config END;
  ASSERT bad IS NULL, E'settings wrong after 084:\n' || bad;
  ASSERT (SELECT count(*) FROM public.before_084 WHERE name LIKE 'gone:%' AND config ? 'llm_config') = 12, 'fixture wrong';

  SELECT string_agg(b.kind || ' ' || b.name, E'\n') INTO bad
  FROM public.before_084 b JOIN public.rows_084 r USING (kind, id)
  WHERE b.name NOT LIKE 'gone:%' AND r.version <> b.version;
  ASSERT bad IS NULL, E'written without need:\n' || bad;
END $$;
