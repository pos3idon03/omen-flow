export type ApprovalStatus = 'pending' | 'approved' | 'rejected' | 'superseded';
export type ApprovalDecision = 'approved' | 'rejected';

export interface Approval {
  id: string;
  workflow_id: string;
  workflow_name: string;
  thread_id: string;
  node_name: string;
  title: string;
  /** Markdown. */
  description: string;
  status: ApprovalStatus;
  operational_role_name: string | null;
  requested_by_name: string | null;
  resolved_at: string | null;
  created_at: string | null;
}

export interface ApprovalLists {
  /** Waiting for the person who is signed in. */
  to_give: Approval[];
  /** Asked for by that person, waiting for someone else. */
  to_receive: Approval[];
  done: Approval[];
}
