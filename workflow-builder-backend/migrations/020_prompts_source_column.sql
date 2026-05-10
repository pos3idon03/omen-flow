-- Add source column to prompts table to distinguish Fabric-imported prompts
-- from user-created ones.

ALTER TABLE prompts ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'user';

CREATE INDEX IF NOT EXISTS idx_prompts_source ON prompts(source);
