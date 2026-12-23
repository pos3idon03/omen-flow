import type { Approval } from '../types/approval';

/** One row as `_to_response` in the backend's `routes/approvals.py` sends it: a guarded tool, for the role Finance. */
export function approvalRow(over: Partial<Approval> = {}): Approval {
  return {
    id: 'e5f6a7b8-9012-cdef-3456-7890abcdef01',
    workflow_id: 'a1b2c3d4-5678-9abc-def0-1234567890ab',
    workflow_name: 'Board memo',
    thread_id: 'thread-1',
    node_name: 'Writer',
    title: 'Board memo requires approval',
    description: '**to**: board',
    status: 'pending',
    operational_role_id: '0d0d0d0d-0000-4000-8000-000000000001',
    operational_role_name: 'Finance',
    requested_by: '0d0d0d0d-0000-4000-8000-000000000002',
    requested_by_name: 'ana',
    requested_by_email: 'ana@example.com',
    resolved_by: null,
    resolved_at: null,
    created_at: '2026-12-01T10:00:00+00:00',
    metadata: {
      agent_name: 'Writer',
      action_type: 'guard',
      tool_name: 'send_memo',
      tool_display_name: 'Send Memo',
      content_preview: { type: 'generic', args: { to: 'board' } },
      target_type: 'workflow',
      original_input: { query: 'Write the memo', attachments: [] },
    },
    run_id: null,
    ...over,
  };
}

/** What the server makes of a request that nobody answered before its deadline. */
export const timedOutRow = (over: Partial<Approval> = {}): Approval => approvalRow({
  status: 'rejected', expires_at: '2026-12-02T10:00:00+00:00', resolved_at: '2026-12-02T10:00:30+00:00', ...over,
  metadata: { ...approvalRow().metadata, ...over.metadata, resolved_via: 'expired', feedback: 'No answer in time' },
});

export const RUN_OF_ROW = 'e5f6a7b89012cdef34567890abcdef01';

/** The metadata of a guarded tool with these arguments. */
export const guard = (args: Record<string, string>): Approval['metadata'] => ({
  ...approvalRow().metadata, content_preview: { type: 'generic', args },
});

/** The metadata of a question from a human step. */
export const REVIEW: Approval['metadata'] = {
  agent_name: 'Check', action_type: 'input', tool_name: null, tool_display_name: null,
  content_preview: { type: 'review' }, target_type: 'workflow',
};

const FAILED = "Tool 'create_note' has failed 3 times with a permanent error (auth). Please provide guidance: fix the "
  + 'issue, skip this tool, or suggest an alternative approach.\nError: 401 [unauthorized](https://evil.example/)';

/** The metadata of a question about a failing tool (`format_failure_metadata`): no action, no arguments. */
export const FAILURE: Approval['metadata'] = {
  target_type: 'workflow', question: 'tool_failure', tool_name: 'create_note', failure: FAILED,
};

export const PARTLY_DONE = 'This action was interrupted and may already be partly done. Please check before approving.';
export const TOO_LONG =
  'This action is too long to be shown in full, so it cannot be approved. Reject it and ask for a shorter one.';
export const NOT_IN_FULL = 'This action cannot be shown in full here, so it cannot be approved. Reject it and ask again.';

const clip = (text: string) => (text.length <= 2000 ? text : `${text.slice(0, 2000)}\n… (shortened)`);

/** The fields of a guard in an event, as `build_guard_data` and `describe_pause` in the backend make them. */
export const guardEvent = (args: Record<string, string>, preview: { too_long?: boolean } = {}) => ({
  interrupted: true,
  interrupt_id: 'i1',
  interrupt_prompt: 'Writer wants to send memo',
  interrupt_node: 'Writer',
  interrupt_type: 'guard',
  notification_channel: 'chat',
  tool_name: 'send_memo',
  tool_args: Object.fromEntries(Object.entries(args).map(([k, v]) => [k, clip(v)])),
  tool_call_id: 'c1',
  args_digest: 'd1',
  agent_name: 'Writer',
  tool_display_name: 'Send Memo',
  approval_metadata: {
    agent_name: 'Writer',
    action_type: 'guard',
    tool_name: 'send_memo',
    tool_display_name: 'Send Memo',
    content_preview: { type: 'generic', args, ...preview },
  },
});

/** The same for `check_tool_failure_escalation`, which always asks a reviewer. */
export const failureEvent = {
  interrupted: true,
  interrupt_id: 'i2',
  interrupt_prompt: FAILED,
  interrupt_node: 'Writer',
  interrupt_type: 'tool_failure',
  notification_channel: 'approvals_page',
  tool_name: 'create_note',
  error_category: 'auth',
};

const READ_FIRST = 'This action waits for your answer. Read it first, then answer again.';

/** The open question as a refusal carries it (`_not_shown` in `pause_gate.py`): equal to its `interrupt` event. */
export const openQuestion = (args: Record<string, string>, interrupt_id = 'i-open') => ({
  type: 'interrupt' as const, thread_id: 'thread-1', workflow_id: 'wf', ...guardEvent(args), interrupt_id,
});

/** The last event of a stream whose answer did not name the open question. `question` is not for everybody. */
export const notShownEvent = (question?: object) => ({
  type: 'error' as const, message: READ_FIRST, code: 'question_not_shown', ...(question ? { question } : {}),
});

/** The body of the same refusal with status 409. */
export const notShownBody = (question?: object) => ({
  detail: READ_FIRST, code: 'question_not_shown', ...(question ? { question } : {}),
});

/** That refusal as a request function of `api/` rejects. */
export const notShownError = (question?: object) =>
  Object.assign(new Error(READ_FIRST), { code: 'question_not_shown', question });

/** What `ReviewerRequiredError` says, as an error event and as a refused request. It brings no question. */
const REVIEWER_FIRST = "This is waiting for a reviewer's approval. It will continue once they answer.";
export const reviewerWaitsEvent = { type: 'error' as const, message: REVIEWER_FIRST, code: 'waiting_for_reviewer' };
export const reviewerWaitsError = () => Object.assign(new Error(REVIEWER_FIRST), { code: 'waiting_for_reviewer' });
