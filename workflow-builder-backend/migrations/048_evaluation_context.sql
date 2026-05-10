-- Add execution context columns to evaluations for richer LLM-as-Judge scoring.

ALTER TABLE evaluations ADD COLUMN IF NOT EXISTS user_message TEXT;
ALTER TABLE evaluations ADD COLUMN IF NOT EXISTS final_response TEXT;
ALTER TABLE evaluations ADD COLUMN IF NOT EXISTS workflow_name TEXT;
