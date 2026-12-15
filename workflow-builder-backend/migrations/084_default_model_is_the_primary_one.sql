-- Nodes and agents that still carry the model every new one used to get, gemini /
-- gemini-2.5-flash, lose their llm_config. Without one they use the primary model of
-- the settings (model_in_use in app/features/workflow/llm_provider.py).
-- Set a primary model in Settings, or LLM_MODEL, first: without one, the small local Ollama
-- model is used.
-- One statement, so nothing is half done without an outer transaction, and safe to
-- repeat. deployment/scripts holds no rows: apply this file by hand to a hosted database.
--
-- Cannot be undone from the data: afterwards these rows look like new ones. To be able
-- to go back, dump nodes and standalone_agents first (it can hold keys):
--   (umask 077; docker exec app-db sh -c \
--     'pg_dump -Fc -t nodes -t standalone_agents -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/before-084.dump)
--
-- Nobody chose what goes: the model picker has always saved the config_id of the chosen
-- configuration, also for this model. Only the shape of the old default goes: that model,
-- with max_tokens and temperature, whatever they are (4096 or 16384, 0 or 0.1 were shipped).
-- With a config_id, a key or an address of its own, or any other setting, it stays.
-- Empty or null ones count as missing.
--
-- llm_config is only at the top of config. The members of a crew, the sides of a debate,
-- plans and deep agents have no model of their own: they use the one of their agent.
-- Only data changes, so PostgREST need not reload its schema.
WITH configs AS (
  SELECT 'node' AS kind, id, config FROM public.nodes
  UNION ALL
  SELECT 'agent', id, config FROM public.standalone_agents
), models AS (
  SELECT kind, id, config,
         CASE WHEN jsonb_typeof(config->'llm_config') = 'object' -- "-" fails on a single value
              THEN jsonb_strip_nulls(config->'llm_config') END AS llm_config
  FROM configs
), old_default AS (
  SELECT kind, id, config FROM models
  WHERE llm_config->'llm' @> '{"vendor_name": "gemini", "name": "gemini-2.5-flash"}'
    AND llm_config->'llm' <@ '{"vendor_name": "gemini", "name": "gemini-2.5-flash", "api_key": "", "base_url": ""}'
    AND llm_config - ARRAY['llm', 'max_tokens', 'temperature'] <@ '{"config_id": "", "api_key": "", "base_url": ""}'
), cleaned_nodes AS (
  -- The old config is compared so that a change saved meanwhile is never overwritten.
  UPDATE public.nodes n SET config = o.config - 'llm_config'
  FROM old_default o
  WHERE o.kind = 'node' AND n.id = o.id AND n.config = o.config
)
UPDATE public.standalone_agents a SET config = o.config - 'llm_config'
FROM old_default o
WHERE o.kind = 'agent' AND a.id = o.id AND a.config = o.config;
