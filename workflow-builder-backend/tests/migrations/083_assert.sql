-- Assertions after 083, on the rows of 083_fixture.sql.
\set ON_ERROR_STOP 1
DO $$
DECLARE
  bad text;
BEGIN
  ASSERT NOT EXISTS (SELECT 1 FROM public.tools WHERE name = 'gone'), 'a removed tool is still there';
  ASSERT (SELECT count(*) FROM public.tools WHERE name = 'kept') = 4, 'a custom or another tool is lost';

  ASSERT (SELECT array_agg(content ORDER BY content) FROM public.workflow_memories)
         = ARRAY['custom', 'of the workflow', 'other'], 'memories wrong';
  ASSERT (SELECT tool_id FROM public.workflow_memories WHERE content = 'of the workflow') IS NULL, 'points at a removed tool';

  SELECT string_agg(format('%s: %s', c.name, r.config), E'\n') INTO bad
  FROM public.configs_083 c
  LEFT JOIN (SELECT 'node' AS kind, name, config FROM public.nodes
             UNION ALL SELECT 'agent', name, config FROM public.standalone_agents) r USING (name)
  WHERE r.config IS DISTINCT FROM c.after;
  ASSERT bad IS NULL, E'settings wrong after 083:\n' || bad;
  ASSERT (SELECT count(*) FROM public.nodes JOIN public.configs_083 USING (name)) = 14
     AND (SELECT count(*) FROM public.standalone_agents JOIN public.configs_083 USING (name)) = 14, 'node or agent lost';
  ASSERT NOT EXISTS (
    SELECT 1 FROM public.versions_083 v
    JOIN (SELECT id, xmin::text AS version FROM public.nodes
          UNION ALL SELECT id, xmin::text FROM public.standalone_agents) r USING (id)
    WHERE v.name LIKE 'as it was%' AND r.version <> v.version), 'a row without a match was written';
END $$;
