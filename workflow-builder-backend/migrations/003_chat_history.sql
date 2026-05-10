-- Chat history tables: conversations + messages

CREATE TABLE IF NOT EXISTS chat_conversations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title       text NOT NULL DEFAULT 'New Chat',
    mode        text NOT NULL CHECK (mode IN ('manual', 'auto')),
    workflow_id text,
    thread_id   text,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    chat_id        uuid NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
    query          text NOT NULL,
    response       text NOT NULL,
    order_number   integer NOT NULL,
    workflow_name  text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (chat_id, order_number)
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_chat_id_order
    ON chat_messages (chat_id, order_number DESC);
