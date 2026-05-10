-- ============================================================
-- System Settings – add embedding model fallback configuration
-- Adds primary and secondary embedding model references to the
-- single-row system_settings table.
-- ============================================================

ALTER TABLE public.system_settings
    ADD COLUMN IF NOT EXISTS primary_embedding_config_id   uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS secondary_embedding_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
