export type ApprovalStatus = 'pending' | 'approved' | 'rejected';

export interface ApprovalContentPreview {
  type: 'linkedin_post' | 'email' | 'telegram_message' | 'review' | 'generic';
  text?: string;
  image_url?: string;
  video_url?: string;
  alt_text?: string;
  article_url?: string;
  article_title?: string;
  visibility?: string;
  to?: string;
  subject?: string;
  body?: string;
  chat_id?: string;
  args?: Record<string, string>;
}

export interface OriginalInput {
  query?: string;
  attachments?: Array<{ name?: string; url?: string; type?: string; storage_path?: string }>;
}

export interface ApprovalMetadata {
  agent_name?: string;
  action_type?: 'guard' | 'input' | 'gate' | 'clarification';
  tool_name?: string | null;
  tool_display_name?: string | null;
  content_preview?: ApprovalContentPreview;
  original_input?: OriginalInput;
}

export interface Approval {
  id: string;
  workflow_id: string;
  workflow_name: string;
  thread_id: string;
  node_name: string;
  title: string;
  description: string;
  status: ApprovalStatus;
  operational_role_id?: string | null;
  operational_role_name?: string | null;
  requested_by?: string | null;
  requested_by_name?: string | null;
  resolved_by?: string | null;
  resolved_at?: string | null;
  created_at?: string | null;
  metadata?: ApprovalMetadata | null;
  run_id?: string | null;
}

export type ApprovalCategory = 'to_give' | 'to_receive' | 'approved' | 'rejected';
