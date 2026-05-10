-- LLM vendor pricing catalog for prompt/completion token costs.
CREATE TABLE IF NOT EXISTS public.llm_vendors (
    id                               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    vendor_name                      TEXT NOT NULL,
    model_name                       TEXT NOT NULL,
    input_cost_per_million_tokens    NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (input_cost_per_million_tokens >= 0),
    output_cost_per_million_tokens   NUMERIC(12, 6) NOT NULL DEFAULT 0 CHECK (output_cost_per_million_tokens >= 0),
    created_at                       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_llm_vendors_vendor_model
    ON public.llm_vendors(vendor_name, model_name);

CREATE INDEX IF NOT EXISTS idx_llm_vendors_created
    ON public.llm_vendors(created_at DESC);

ALTER TABLE public.llm_vendors ENABLE ROW LEVEL SECURITY;

GRANT ALL ON TABLE public.llm_vendors TO anon, authenticated, service_role;

CREATE POLICY "llm_vendors_select_all"
    ON public.llm_vendors FOR SELECT
    USING (true);

CREATE POLICY "llm_vendors_insert_all"
    ON public.llm_vendors FOR INSERT
    WITH CHECK (true);

CREATE POLICY "llm_vendors_update_all"
    ON public.llm_vendors FOR UPDATE
    USING (true)
    WITH CHECK (true);

CREATE POLICY "llm_vendors_delete_all"
    ON public.llm_vendors FOR DELETE
    USING (true);

NOTIFY pgrst, 'reload schema';
