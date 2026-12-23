export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'superseded';
export type ApprovalDecision = 'approved' | 'rejected';

/** What the person wrote and attached when the run began. */
export interface OriginalInput {
  query?: string;
  attachments?: Array<{ name?: string; type?: string }>;
}

export interface ApprovalMetadata {
  agent_name?: string;
  /** 'guard' for a tool that waits for an answer before it runs. */
  action_type?: string;
  tool_name?: string | null;
  tool_display_name?: string | null;
  /** `args` are the arguments with which a guarded tool will run. With `too_long` they are not complete. */
  content_preview?: { type: string; args?: Record<string, string>; too_long?: boolean };
  original_input?: OriginalInput;
  /** 'agent' when it was asked in a chat with one agent: `workflow_name` is then the name of the agent. */
  target_type?: string;
  /** A warning for whoever answers, in plain text: the action may have been done in part already. */
  note?: string;
  /** 'tool_failure' when the agent asks what to do about a tool that keeps failing; `failure` then says it all. */
  question?: string;
  failure?: string;
  /** 'expired' when nobody answered in time: the status is then `rejected`. */
  resolved_via?: string;
  /** Why it was closed without an answer. `closed_reason` is a sentence, when there is one. */
  closed_by?: string;
  closed_reason?: string;
  [key: string]: unknown;
}

export interface Approval {
  id: string;
  workflow_id: string;
  workflow_name: string;
  thread_id: string;
  node_name: string;
  title: string;
  /** Markdown, except for a guarded tool: see `metadata`. */
  description: string;
  status: ApprovalStatus;
  /** Null when anyone with the Builder role may answer. */
  operational_role_id: string | null;
  operational_role_name: string | null;
  requested_by: string | null;
  requested_by_name: string | null;
  /** An older server does not send it. */
  requested_by_email?: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string | null;
  /** Null when it never expires. An older server does not send it. */
  expires_at?: string | null;
  metadata: ApprovalMetadata | null;
  run_id: string | null;
}

export interface ApprovalLists {
  /** Waiting for the person who is signed in. */
  to_give: Approval[];
  /** Asked for by that person, waiting for someone else. */
  to_receive: Approval[];
  done: Approval[];
}
