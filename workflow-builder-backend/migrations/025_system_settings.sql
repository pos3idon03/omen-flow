-- ============================================================
-- System Settings – global LLM preferences & SOUL description
-- Single-row table for application-wide configuration.
-- ============================================================

CREATE TABLE IF NOT EXISTS public.system_settings (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    primary_llm_config_id   uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    secondary_llm_config_id uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    tertiary_llm_config_id  uuid REFERENCES public.llm_configs(id) ON DELETE SET NULL,
    soul_north_star         text,
    soul_entity_profile     text,
    soul_voice_tone_style   text,
    soul_operational_logic  text,
    soul_cultural_values    text,
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now()
);

-- Grant access to Supabase roles
GRANT ALL ON TABLE public.system_settings TO anon, authenticated, service_role;

-- Notify PostgREST to refresh its schema cache
NOTIFY pgrst, 'reload schema';
