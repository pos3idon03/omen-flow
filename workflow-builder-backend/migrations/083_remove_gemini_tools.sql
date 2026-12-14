-- Remove the four built-in tools that only worked through Gemini: google_search,
-- google_maps, url_context and code_execution. Their files in
-- app/features/tools/instructions are gone too, so the seeder does not add them again.
-- (A backend of an older version still has the files and would: update it first.)
-- One statement, so nothing is half done without an outer transaction, and safe to
-- repeat. deployment/scripts holds no rows: apply this file by hand to a hosted database.
--
-- Only rows without an address are built-in. One with an address is a server that
-- somebody added, also when it names the same source_tool, and stays. tool_type is not
-- looked at: it can be 'library' or 'langchain'.
--
-- What points at the removed rows:
--   workflow_memories.tool_id -> tools(id), SET NULL: memories of the tool itself are
--     deleted as in 078, nothing would find them again. Those of a workflow stay.
--   nodes.config and standalone_agents.config: skills, tool_configs, skill_approval_configs
--     and deep_agent_config.interrupt_tools. 078 left such ids. Here they go, because the
--     forms cannot show or untick a tool that does not exist, and saving still checks its
--     approval: with a deleted Slack bot in it, nobody could save that agent again.
--     workflows.state holds no tools.
-- Only data changes, so PostgREST need not reload its schema.
WITH gone AS (
  SELECT id FROM public.tools
  WHERE source_tool IN ('google_search', 'google_maps', 'url_context', 'code_execution')
    AND btrim(COALESCE(url, '')) = ''
), removed AS (
  SELECT ARRAY(SELECT id::text FROM gone) AS ids,
         ARRAY['google_search', 'google_maps', 'url_context', 'code_execution'] AS names
), memories AS (
  DELETE FROM public.workflow_memories
  WHERE scope = 'tool' AND tool_id IN (SELECT id FROM gone)
), configs AS (
  SELECT 'node' AS kind, id, config FROM public.nodes
  UNION ALL
  SELECT 'agent', id, config FROM public.standalone_agents
), cleaned AS (
  SELECT c.kind, c.id, c.config,
         c.config
         || CASE WHEN jsonb_typeof(c.config->'skills') = 'array'
                 THEN jsonb_build_object('skills', s.kept) ELSE '{}' END
         || CASE WHEN jsonb_typeof(c.config->'tool_configs') = 'object'
                 THEN jsonb_build_object('tool_configs', (c.config->'tool_configs') - k.ids) ELSE '{}' END
         || CASE WHEN jsonb_typeof(c.config->'skill_approval_configs') = 'object'
                 THEN jsonb_build_object('skill_approval_configs', (c.config->'skill_approval_configs') - k.ids) ELSE '{}' END
         || CASE WHEN jsonb_typeof(c.config#>'{deep_agent_config,interrupt_tools}') = 'array'
                 THEN jsonb_build_object('deep_agent_config', (c.config->'deep_agent_config') || jsonb_build_object('interrupt_tools', i.kept))
                 ELSE '{}' END AS new_config
  FROM configs c
  CROSS JOIN removed r
  -- A skill is the id of a tool, or a whole tool with its own id, source_tool and url.
  CROSS JOIN LATERAL (
    SELECT COALESCE(jsonb_agg(e.skill ORDER BY e.nr) FILTER (WHERE NOT e.is_gone), '[]') AS kept,
           array_agg(e.skill->>'id') FILTER (WHERE e.is_gone AND e.skill->>'id' IS NOT NULL) AS inline_ids,
           array_agg(COALESCE(e.skill->>'id', e.skill#>>'{}')) FILTER (WHERE NOT e.is_gone) AS kept_ids,
           COALESCE(bool_or(e.has_address), false) AS has_server
    FROM (
      SELECT a.skill, a.nr,
             CASE jsonb_typeof(a.skill)
               WHEN 'string' THEN a.skill#>>'{}' = ANY (r.ids)
               WHEN 'object' THEN btrim(COALESCE(a.skill->>'url', '')) = ''
                 AND (COALESCE(a.skill->>'id' = ANY (r.ids), false) OR COALESCE(a.skill->>'source_tool' = ANY (r.names), false))
               ELSE false
             END AS is_gone,
             btrim(COALESCE(a.skill->>'url', t.url, '')) <> '' AS has_address
      FROM jsonb_array_elements(CASE WHEN jsonb_typeof(c.config->'skills') = 'array' THEN c.config->'skills' ELSE '[]' END)
           WITH ORDINALITY AS a(skill, nr)
      LEFT JOIN public.tools t ON t.id::text = a.skill#>>'{}'
    ) e
  ) s
  -- A tool that stays must not lose its reviewer; a setting too many does no harm. So what
  -- a skill that stays has as its id is never removed. interrupt_tools (listed) also holds
  -- names of tools, and a server of the user can offer a tool with any name: with a server
  -- among the skills, only ids of removed rows go from it.
  CROSS JOIN LATERAL (
    SELECT ARRAY(SELECT unnest(r.ids || s.inline_ids) EXCEPT SELECT unnest(s.kept_ids)) AS ids,
           ARRAY(SELECT unnest(r.ids || CASE WHEN NOT s.has_server THEN r.names || s.inline_ids END)
                 EXCEPT SELECT unnest(s.kept_ids)) AS listed
  ) k
  CROSS JOIN LATERAL (
    SELECT COALESCE(jsonb_agg(a.tool ORDER BY a.nr), '[]') AS kept
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(c.config#>'{deep_agent_config,interrupt_tools}') = 'array'
                                   THEN c.config#>'{deep_agent_config,interrupt_tools}' ELSE '[]' END)
         WITH ORDINALITY AS a(tool, nr)
    WHERE jsonb_typeof(a.tool) <> 'string'
       OR a.tool#>>'{}' <> ALL (k.listed)
  ) i
  WHERE jsonb_typeof(c.config) = 'object'
), cleaned_nodes AS (
  -- The old config is compared so that a change saved meanwhile is never overwritten.
  UPDATE public.nodes n SET config = c.new_config
  FROM cleaned c
  WHERE c.kind = 'node' AND n.id = c.id AND n.config = c.config AND c.new_config <> c.config
), cleaned_agents AS (
  UPDATE public.standalone_agents a SET config = c.new_config
  FROM cleaned c
  WHERE c.kind = 'agent' AND a.id = c.id AND a.config = c.config AND c.new_config <> c.config
)
DELETE FROM public.tools WHERE id IN (SELECT id FROM gone);
