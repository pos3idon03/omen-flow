-- Add user_id to trigger_channels so channels created from
-- chat-frontend can be scoped to the user who activated them.
ALTER TABLE trigger_channels
  ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES auth.users(id);
