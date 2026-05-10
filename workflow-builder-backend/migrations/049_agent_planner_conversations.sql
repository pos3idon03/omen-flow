-- Agent planner conversation persistence

CREATE TABLE IF NOT EXISTS agent_planner_conversations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     text,
    title       text NOT NULL DEFAULT 'New Planner Chat',
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_planner_conversations_user_id
    ON agent_planner_conversations (user_id);

CREATE TABLE IF NOT EXISTS agent_planner_messages (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id uuid NOT NULL REFERENCES agent_planner_conversations(id) ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    message_type    text NOT NULL DEFAULT 'message',
    metadata        jsonb DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_agent_planner_messages_conversation_id
    ON agent_planner_messages (conversation_id, created_at ASC);
