-- Allow chat_messages.response to default to empty string so that
-- "pending" messages (user query saved before the workflow completes)
-- can be inserted without an immediate response value.

ALTER TABLE chat_messages
  ALTER COLUMN response SET DEFAULT '';
