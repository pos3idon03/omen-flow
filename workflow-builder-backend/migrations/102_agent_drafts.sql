-- Publishing control. An agent with needs_approval keeps a saved change in draft, until another person approves it.
-- name, description and config stay what runs use, so a reader that knows nothing of drafts never gets one.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks standalone_agents for a moment and rewrites no rows. Row security and grants of the table cover the columns.
-- To undo, after publishing or discarding the drafts:
--   ALTER TABLE public.standalone_agents DROP COLUMN needs_approval, DROP COLUMN draft, DROP COLUMN draft_revision;
ALTER TABLE public.standalone_agents
    ADD COLUMN IF NOT EXISTS needs_approval boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS draft          jsonb,
    ADD COLUMN IF NOT EXISTS draft_revision text;

COMMENT ON COLUMN public.standalone_agents.draft IS
    'The saved change that no run uses yet: name, description and config, who changed them, and whether it waits for approval.';
COMMENT ON COLUMN public.standalone_agents.draft_revision IS
    'Another one after every change of the texts or the config of the draft, so that nothing is approved that was not seen.';

NOTIFY pgrst, 'reload schema';
