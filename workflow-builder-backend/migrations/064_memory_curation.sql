-- Add human curation columns to workflow_memories.
-- pinned: always inject into every run regardless of similarity score.
-- source: 'auto' (LLM-extracted) or 'human' (manually created/edited).

ALTER TABLE workflow_memories ADD COLUMN IF NOT EXISTS pinned BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE workflow_memories ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'auto';
