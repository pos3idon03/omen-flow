-- The saved workflow that a conversation with the workflow planner is about. Conversations of before this
-- get none: they were about a new workflow. Row security and grants of 097 cover the new column.
--
-- Safe to repeat. deployment/scripts/schema_backend.sql holds the same statements.
-- Locks workflow_planner_conversations, a table of some hundreds of rows, and stops writes to workflows
-- (not reads) for a moment, to add the foreign key. Rewrites no rows.
-- To undo: ALTER TABLE public.workflow_planner_conversations DROP COLUMN workflow_id; the index goes with it.
ALTER TABLE public.workflow_planner_conversations
    ADD COLUMN IF NOT EXISTS workflow_id uuid REFERENCES public.workflows(id) ON DELETE CASCADE;

COMMENT ON COLUMN public.workflow_planner_conversations.workflow_id IS
    'The saved workflow this conversation is about, and is deleted with. NULL: about a new workflow.';

-- Deleting a workflow: WHERE workflow_id = <id>. Holds only the conversations about a saved workflow.
-- The lists of a person, WHERE user_id = <id> AND workflow_id = <id> (or IS NULL) ORDER BY created_at DESC,
-- need no index of their own: the one on user_id leaves some hundred rows to filter and sort.
CREATE INDEX IF NOT EXISTS idx_workflow_planner_conversations_workflow_id
    ON public.workflow_planner_conversations (workflow_id)
    WHERE workflow_id IS NOT NULL;

NOTIFY pgrst, 'reload schema';
