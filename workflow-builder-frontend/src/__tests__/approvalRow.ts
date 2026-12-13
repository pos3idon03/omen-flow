import type { Approval } from '../types/approval';

/** One row as `_to_response` in the backend's `routes/approvals.py` sends it: a guarded tool, for the role Finance. */
export function approvalRow(over: Partial<Approval> = {}): Approval {
  return {
    id: 'e5f6a7b8-9012-cdef-3456-7890abcdef01',
    workflow_id: 'a1b2c3d4-5678-9abc-def0-1234567890ab',
    workflow_name: 'Board memo',
    thread_id: 'thread-1',
    node_name: 'Writer',
    title: 'Writer wants to send memo',
    description: '**to**: board',
    status: 'pending',
    operational_role_id: '0d0d0d0d-0000-4000-8000-000000000001',
    operational_role_name: 'Finance',
    requested_by: '0d0d0d0d-0000-4000-8000-000000000002',
    requested_by_name: 'ana',
    resolved_by: null,
    resolved_at: null,
    created_at: '2026-12-01T10:00:00+00:00',
    metadata: {
      agent_name: 'Writer',
      action_type: 'guard',
      tool_name: 'send_memo',
      tool_display_name: 'Send Memo',
      content_preview: { type: 'generic', args: { to: 'board' } },
    },
    run_id: null,
    ...over,
  };
}

export const RUN_OF_ROW = 'e5f6a7b89012cdef34567890abcdef01';

/** The metadata of a guarded tool with these arguments. */
export const guard = (args: Record<string, string>): Approval['metadata'] => ({
  ...approvalRow().metadata, content_preview: { type: 'generic', args },
});

/** The metadata of a question from a human step. */
export const REVIEW: Approval['metadata'] = {
  agent_name: 'Check', action_type: 'approver', tool_name: null, tool_display_name: null,
  content_preview: { type: 'review' },
};
