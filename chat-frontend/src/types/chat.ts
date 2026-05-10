import type { Attachment } from './execution';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system' | 'interrupt';
  content: string;
  attachments?: Attachment[];
  timestamp: string;
  workflowName?: string;
  interruptNode?: string;
  interruptContent?: string;
  interruptType?: string;
  notificationChannel?: string;
}

export interface Conversation {
  id: string;
  title: string;
  workflowId?: string;
  mode: 'manual' | 'auto';
  messages: ChatMessage[];
  createdAt: string;
  threadId?: string;
  interruptWorkflowId?: string;
  activeRunId?: string;
  jobPositionId?: string;
  agentId?: string;
  conversationType?: 'workflow' | 'agent' | 'free_planning';
}

export interface WorkflowMatch {
  id: string;
  name: string;
  description: string;
}

export interface RouteMatchResponse {
  matched_workflow: WorkflowMatch | null;
  alternatives: WorkflowMatch[];
  available_workflows: WorkflowMatch[];
}

export interface PendingRouteMatch {
  userMessage: string;
  documentContext?: string;
  files?: File[];
  matchedWorkflow: WorkflowMatch | null;
  alternatives: WorkflowMatch[];
  attachments?: Attachment[];
  userMessageId?: string;
  messageRecordId?: string;
  rejected: boolean;
  rejectionReason?: string;
}
