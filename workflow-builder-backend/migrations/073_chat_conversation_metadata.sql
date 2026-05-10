-- Add metadata columns to chat_conversations for threads table view.
-- Stores which job position triggered the conversation, what type it is,
-- the original user query, and optionally the standalone agent ID.

ALTER TABLE chat_conversations
    ADD COLUMN IF NOT EXISTS job_position_id uuid REFERENCES public.job_positions(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS conversation_type text CHECK (conversation_type IN ('workflow', 'agent', 'free_planning')),
    ADD COLUMN IF NOT EXISTS initial_query text,
    ADD COLUMN IF NOT EXISTS agent_id text;

CREATE INDEX IF NOT EXISTS idx_chat_conversations_job_position
    ON chat_conversations (job_position_id);

CREATE INDEX IF NOT EXISTS idx_chat_conversations_type
    ON chat_conversations (conversation_type);

NOTIFY pgrst, 'reload schema';
