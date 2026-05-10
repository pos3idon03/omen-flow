ALTER TABLE public.workflows
  ADD COLUMN IF NOT EXISTS pii_guard_config jsonb DEFAULT NULL;
