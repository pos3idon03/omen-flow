-- ============================================================
-- System Settings – add OCR LLM model configuration
-- Adds primary and secondary OCR LLM references to the
-- single-row system_settings table.
-- ============================================================

ALTER TABLE public.system_settings
    ADD COLUMN IF NOT EXISTS primary_ocr_llm_config_id   uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS secondary_ocr_llm_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
