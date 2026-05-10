-- Add granular cost columns to logger_activity.
-- prompt_tokens_cost and completion_tokens_cost store per-token-type costs;
-- total_cost remains the sum of both.
ALTER TABLE public.logger_activity
    ADD COLUMN IF NOT EXISTS prompt_tokens_cost NUMERIC(12, 6) NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS completion_tokens_cost NUMERIC(12, 6) NOT NULL DEFAULT 0;

NOTIFY pgrst, 'reload schema';
