-- Add examples column to prompts table for few-shot planning guidance
ALTER TABLE prompts ADD COLUMN IF NOT EXISTS examples text NOT NULL DEFAULT '';
