-- Rows for 084, applied after 083: the same settings on a node and on an agent.
-- What is 'gone' must lose its llm_config and nothing else; the rest must not be written.
\set ON_ERROR_STOP 1
CREATE TABLE public.configs_084 (name text PRIMARY KEY, config jsonb);
INSERT INTO public.configs_084 VALUES
  -- The defaults that the builder and the backend once put into new nodes.
  ('gone: from the builder',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0.0}, "prompt": {"task": "gemini-2.5-flash"}, "skills": ["x"], "capability": "read_only"}'),
  ('gone: made by the system',
   '{"approval_mode": "input", "llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 16384, "temperature": 0.1}}'),
  ('gone: of a human node',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 16384, "temperature": 0.0}}'),
  ('gone: nothing but the model',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}}}'),
  ('gone: empty and null settings',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash", "api_key": null}, "config_id": null, "api_key": "", "base_url": "", "max_tokens": null}, "temperature": 1}'),
  ('gone: of a crew',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0}, "execution_mode": "crew", "crew_config": {"members": [{"name": "a", "role": "b", "tools": []}], "max_rounds": 5}, "deep_agent_config": {"enable_subagents": true}, "plan_config": {"max_plan_steps": 3}}'),
  ('kept: chosen',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0.0, "config_id": "c0000000-0000-0000-0000-000000000001"}}'),
  ('kept: own key',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0.0, "api_key": "k"}}'),
  ('kept: own key beside the name',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash", "api_key": "k"}, "max_tokens": 4096, "temperature": 0.0}}'),
  ('kept: own address',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0.0, "base_url": "https://models.example"}}'),
  ('kept: another setting',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0.0, "api_base": "https://models.example"}}'),
  ('kept: another model',
   '{"llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash-image"}, "max_tokens": 4096, "temperature": 0.0}}'),
  ('kept: another vendor',
   '{"llm_config": {"llm": {"vendor_name": "vertex_ai", "name": "gemini-2.5-flash"}, "max_tokens": 4096, "temperature": 0.0}}'),
  ('kept: shape of a row',
   '{"llm_config": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}}'),
  -- Nothing in the app writes or reads a model here.
  ('kept: an unknown place',
   '{"crew_config": {"members": [{"name": "a", "llm_config": {"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}}}]}}'),
  ('kept: no model',          '{"prompt": {"task": "x"}}'),
  ('kept: empty',             '{}'),
  ('kept: null',              '{"llm_config": null}'),
  ('kept: empty model',       '{"llm_config": {}}'),
  ('kept: null in the model', '{"llm_config": {"llm": null, "max_tokens": 4096}}'),
  ('kept: model as text',     '{"llm_config": {"llm": "gemini-2.5-flash"}}'),
  ('kept: model as list',     '{"llm_config": {"llm": [{"vendor_name": "gemini", "name": "gemini-2.5-flash"}]}}'),
  ('kept: text',              '{"llm_config": "gemini-2.5-flash"}'),
  ('kept: number',            '{"llm_config": 1}'),
  ('kept: list',              '{"llm_config": [{"llm": {"vendor_name": "gemini", "name": "gemini-2.5-flash"}}]}'),
  ('kept: config is a list',  '["llm_config"]'),
  ('kept: config is text',    '"llm_config"'),
  ('kept: config is null',    'null');

INSERT INTO public.workflows (id, name) VALUES ('a0000000-0000-0000-0000-00000000000a', 'A');
INSERT INTO public.nodes (id, workflow_id, node_type, name, config)
SELECT gen_random_uuid(), 'a0000000-0000-0000-0000-00000000000a', 'agent', name, config FROM public.configs_084;
INSERT INTO public.standalone_agents (name, config) SELECT name, config FROM public.configs_084;

-- xmin of a row changes when it is written.
CREATE VIEW public.rows_084 AS
SELECT 'node' AS kind, id, name, config, xmin::text AS version FROM public.nodes
UNION ALL SELECT 'agent', id, name, config, xmin::text FROM public.standalone_agents;
CREATE TABLE public.before_084 AS SELECT * FROM public.rows_084;
