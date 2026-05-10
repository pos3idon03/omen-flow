-- Optional admin notes per LLM config (human guidance only; not used at runtime).
ALTER TABLE public.llm_configs ADD COLUMN IF NOT EXISTS notes text DEFAULT NULL;

NOTIFY pgrst, 'reload schema';
