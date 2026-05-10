-- Extend ground-truth questions with retrieval metric support and
-- synthetic data generation metadata.

ALTER TABLE rag_ground_truth_questions
    ADD COLUMN IF NOT EXISTS relevant_chunk_ids TEXT[] DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS category TEXT DEFAULT 'general',
    ADD COLUMN IF NOT EXISTS is_synthetic BOOLEAN DEFAULT false,
    ADD COLUMN IF NOT EXISTS source_chunk_ids TEXT[] DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS generation_model TEXT,
    ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'approved',
    ADD COLUMN IF NOT EXISTS difficulty TEXT DEFAULT 'medium';

CREATE INDEX IF NOT EXISTS idx_gt_questions_store_status
    ON rag_ground_truth_questions(rag_store_id, status);
