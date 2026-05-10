-- Add structured metadata column to approvals table.
-- Stores agent_name, action_type, tool_display_name, and content_preview
-- so the frontend can render clean approval cards instead of raw interrupt dumps.

ALTER TABLE public.approvals
ADD COLUMN IF NOT EXISTS metadata JSONB DEFAULT '{}';

COMMENT ON COLUMN public.approvals.metadata IS
    'Structured approval context: agent_name, action_type, tool_display_name, content_preview';
