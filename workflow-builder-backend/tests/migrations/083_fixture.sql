-- Rows for 083, applied after 082. The name of a tool says what must become of it.
\set ON_ERROR_STOP 1
INSERT INTO public.tools (id, name, source_tool, url, tool_type) VALUES
  -- 'library' as they were shipped; 'langchain' because the type of a tool can be changed.
  ('d0000000-0000-0000-0000-000000000001', 'gone', 'google_search',  '',   'library'),
  ('d0000000-0000-0000-0000-000000000002', 'gone', 'google_search',  '',   'langchain'),
  ('d0000000-0000-0000-0000-000000000003', 'gone', 'google_maps',    NULL, 'library'),
  ('d0000000-0000-0000-0000-000000000004', 'gone', 'google_maps',    ' ',  'langchain'),
  ('d0000000-0000-0000-0000-000000000005', 'gone', 'url_context',    '',   'library'),
  ('d0000000-0000-0000-0000-000000000006', 'gone', 'code_execution', NULL, 'library'),
  ('d0000000-0000-0000-0000-000000000011', 'kept', 'google_search',  'https://other.example/mcp', 'mcp'),
  ('d0000000-0000-0000-0000-000000000012', 'kept', 'code_execution', 'https://other.example/mcp', 'library'),
  ('d0000000-0000-0000-0000-000000000013', 'kept', NULL,             '',   'mcp'),
  ('d0000000-0000-0000-0000-000000000014', 'kept', 'searxng_search', '',   'langchain');

INSERT INTO public.workflows (id, name) VALUES ('a0000000-0000-0000-0000-00000000000a', 'A');

INSERT INTO public.workflow_memories (org_id, workflow_id, memory_type, scope, content, tool_id) VALUES
  ('org', NULL, 'lesson', 'tool', 'gone',   'd0000000-0000-0000-0000-000000000001'),
  ('org', NULL, 'lesson', 'tool', 'gone',   'd0000000-0000-0000-0000-000000000006'),
  ('org', NULL, 'lesson', 'tool', 'custom', 'd0000000-0000-0000-0000-000000000011'),
  ('org', NULL, 'lesson', 'tool', 'other',  'd0000000-0000-0000-0000-000000000014'),
  ('org', 'a0000000-0000-0000-0000-00000000000a', 'lesson', 'workflow', 'of the workflow', 'd0000000-0000-0000-0000-000000000001');

-- The same settings on a node and on an agent.
CREATE TABLE public.configs_083 (name text, before jsonb, after jsonb);
INSERT INTO public.configs_083 VALUES
  ('keeps its other tools and their approvals',
   '{"temperature": 0.1, "skills": ["d0000000-0000-0000-0000-000000000014", "d0000000-0000-0000-0000-000000000001", "d0000000-0000-0000-0000-000000000013", "d0000000-0000-0000-0000-000000000006", "d0000000-0000-0000-0000-000000000011"], "tool_configs": {"d0000000-0000-0000-0000-000000000001": {"a": 1}, "d0000000-0000-0000-0000-000000000014": {"b": 2}}, "skill_approval_configs": {"d0000000-0000-0000-0000-000000000001": {"enabled": true, "notification_channel": "slack", "slack_bot_id": "b"}, "d0000000-0000-0000-0000-000000000006": {"enabled": false}, "d0000000-0000-0000-0000-000000000011": {"enabled": true}, "d0000000-0000-0000-0000-000000000014": {"enabled": true, "notification_channel": "slack", "slack_bot_id": "b"}}, "deep_agent_config": {"max_subagent_depth": 2, "interrupt_tools": ["d0000000-0000-0000-0000-000000000014", "d0000000-0000-0000-0000-000000000001", "send_mail"]}, "prompt": {"task": "Mentions d0000000-0000-0000-0000-000000000001 and google_search"}}',
   '{"temperature": 0.1, "skills": ["d0000000-0000-0000-0000-000000000014", "d0000000-0000-0000-0000-000000000013", "d0000000-0000-0000-0000-000000000011"], "tool_configs": {"d0000000-0000-0000-0000-000000000014": {"b": 2}}, "skill_approval_configs": {"d0000000-0000-0000-0000-000000000011": {"enabled": true}, "d0000000-0000-0000-0000-000000000014": {"enabled": true, "notification_channel": "slack", "slack_bot_id": "b"}}, "deep_agent_config": {"max_subagent_depth": 2, "interrupt_tools": ["d0000000-0000-0000-0000-000000000014", "send_mail"]}, "prompt": {"task": "Mentions d0000000-0000-0000-0000-000000000001 and google_search"}}'),
  ('only removed tools',
   '{"skills": ["d0000000-0000-0000-0000-000000000005"], "skill_approval_configs": {"d0000000-0000-0000-0000-000000000005": {"enabled": true}}}',
   '{"skills": [], "skill_approval_configs": {}}'),
  ('whole tools in the skills',
   '{"skills": [{"id": "x", "source_tool": "code_execution"}, {"id": "d0000000-0000-0000-0000-000000000002", "url": ""}, {"source_tool": "url_context", "url": null}, {"id": "y", "source_tool": "searxng_search"}], "skill_approval_configs": {"x": {"enabled": true}, "y": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["x", "y"]}}',
   '{"skills": [{"id": "y", "source_tool": "searxng_search"}], "skill_approval_configs": {"y": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["y"]}}'),
  ('names without a server',
   '{"skills": ["d0000000-0000-0000-0000-000000000014"], "deep_agent_config": {"interrupt_tools": ["google_search", "code_execution", "google_search_2"]}}',
   '{"skills": ["d0000000-0000-0000-0000-000000000014"], "deep_agent_config": {"interrupt_tools": ["google_search_2"]}}'),
  -- The server can offer its own google_search, so the name stays in interrupt_tools.
  ('a removed tool next to a server',
   '{"skills": [{"id": "google_search", "source_tool": "google_search"}, "d0000000-0000-0000-0000-000000000011"], "skill_approval_configs": {"google_search": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["google_search", "d0000000-0000-0000-0000-000000000001"]}}',
   '{"skills": ["d0000000-0000-0000-0000-000000000011"], "skill_approval_configs": {}, "deep_agent_config": {"interrupt_tools": ["google_search"]}}'),
  ('a removed tool with the id of one that stays',
   '{"skills": [{"id": "x", "source_tool": "url_context"}, {"id": "x", "source_tool": "searxng_search"}], "tool_configs": {"x": {"a": 1}}, "skill_approval_configs": {"x": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["x"]}}',
   '{"skills": [{"id": "x", "source_tool": "searxng_search"}], "tool_configs": {"x": {"a": 1}}, "skill_approval_configs": {"x": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["x"]}}'),
  ('as it was 1',
   '{"skills": ["d0000000-0000-0000-0000-000000000011"], "deep_agent_config": {"interrupt_tools": ["google_search"]}}',
   '{"skills": ["d0000000-0000-0000-0000-000000000011"], "deep_agent_config": {"interrupt_tools": ["google_search"]}}'),
  ('as it was 2',
   '{"skills": [{"id": "z", "source_tool": "google_search", "url": "https://other.example/mcp"}], "skill_approval_configs": {"z": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["google_search"]}}',
   '{"skills": [{"id": "z", "source_tool": "google_search", "url": "https://other.example/mcp"}], "skill_approval_configs": {"z": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["google_search"]}}'),
  ('as it was 3',
   '{}',
   '{}'),
  ('as it was 4',
   '{"skills": null, "skill_approval_configs": null, "tool_configs": [], "deep_agent_config": null}',
   '{"skills": null, "skill_approval_configs": null, "tool_configs": [], "deep_agent_config": null}'),
  ('as it was 5',
   '{"skills": "d0000000-0000-0000-0000-000000000001", "skill_approval_configs": "d0000000-0000-0000-0000-000000000001", "deep_agent_config": {"interrupt_tools": "d0000000-0000-0000-0000-000000000001"}}',
   '{"skills": "d0000000-0000-0000-0000-000000000001", "skill_approval_configs": "d0000000-0000-0000-0000-000000000001", "deep_agent_config": {"interrupt_tools": "d0000000-0000-0000-0000-000000000001"}}'),
  ('as it was 6',
   '["d0000000-0000-0000-0000-000000000001"]',
   '["d0000000-0000-0000-0000-000000000001"]'),
  -- Tools that stay under an id or a name of a removed one.
  ('as it was 7',
   '{"skills": [{"id": "google_search", "source_tool": "searxng_search"}], "deep_agent_config": {"interrupt_tools": ["google_search"]}}',
   '{"skills": [{"id": "google_search", "source_tool": "searxng_search"}], "deep_agent_config": {"interrupt_tools": ["google_search"]}}'),
  ('as it was 8',
   '{"skills": [{"id": "d0000000-0000-0000-0000-000000000001", "url": "https://other.example/mcp"}], "skill_approval_configs": {"d0000000-0000-0000-0000-000000000001": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["d0000000-0000-0000-0000-000000000001"]}}',
   '{"skills": [{"id": "d0000000-0000-0000-0000-000000000001", "url": "https://other.example/mcp"}], "skill_approval_configs": {"d0000000-0000-0000-0000-000000000001": {"enabled": true}}, "deep_agent_config": {"interrupt_tools": ["d0000000-0000-0000-0000-000000000001"]}}');
INSERT INTO public.nodes (id, workflow_id, node_type, name, config)
SELECT gen_random_uuid(), 'a0000000-0000-0000-0000-00000000000a', 'agent', name, before FROM public.configs_083;
INSERT INTO public.standalone_agents (name, config) SELECT name, before FROM public.configs_083;
-- To see which rows are written: xmin of a row changes with it.
CREATE TABLE public.versions_083 AS
SELECT id, name, xmin::text AS version FROM public.nodes UNION ALL SELECT id, name, xmin::text FROM public.standalone_agents;
