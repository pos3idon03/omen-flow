-- Add user ownership to chat conversations for per-user isolation.

ALTER TABLE chat_conversations
    ADD COLUMN IF NOT EXISTS user_id TEXT;

CREATE INDEX IF NOT EXISTS idx_chat_conversations_user_id
    ON chat_conversations (user_id);
