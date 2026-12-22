-- How many input tokens of a model call came from the provider's cache, and what those cost.
-- Rows logged before this get 0 cached tokens; vendors get no cached price (NULL).
--
-- Safe to repeat: where the column exists, ADD COLUMN IF NOT EXISTS skips its CHECK too.
-- deployment/scripts/schema_backend.sql holds the same statements.
-- Locks logger_activity while the CHECK reads the table once; no row is rewritten.
ALTER TABLE public.logger_activity
    ADD COLUMN IF NOT EXISTS cached_prompt_tokens integer NOT NULL DEFAULT 0
        CONSTRAINT logger_activity_cached_prompt_tokens_check CHECK (cached_prompt_tokens >= 0);
COMMENT ON COLUMN public.logger_activity.cached_prompt_tokens IS
    'Input tokens that came from the provider''s cache. A subset of prompt_tokens: never add the two.';

ALTER TABLE public.llm_vendors
    ADD COLUMN IF NOT EXISTS cached_input_cost_per_million_tokens numeric(12, 6)
        CONSTRAINT llm_vendors_cached_input_cost_per_million_tokens_check CHECK (cached_input_cost_per_million_tokens >= 0);
COMMENT ON COLUMN public.llm_vendors.cached_input_cost_per_million_tokens IS
    'Price of input tokens from the provider''s cache. NULL: not known, charge input_cost_per_million_tokens. 0: free.';

NOTIFY pgrst, 'reload schema';
