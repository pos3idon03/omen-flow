-- ============================================================
-- System Settings – decision models
-- The models that answer typed decisions (Jev of TypeSafe, at its own API or any host
-- of it, or a chat model in its place), primary first, and how sure an answer must be
-- before a router acts on it. See app/features/decisions.
-- Only columns are added, so this is safe to repeat.
-- ============================================================

ALTER TABLE public.system_settings
    ADD COLUMN IF NOT EXISTS primary_decision_config_id    uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS secondary_decision_config_id  uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS decision_confidence_threshold double precision NOT NULL DEFAULT 0.6
        CHECK (decision_confidence_threshold BETWEEN 0 AND 1);

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
