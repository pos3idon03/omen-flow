-- Add base_url column to llm_configs for external LLM providers (e.g. Ollama).
ALTER TABLE public.llm_configs ADD COLUMN IF NOT EXISTS base_url text DEFAULT NULL;
