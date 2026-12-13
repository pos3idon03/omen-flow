import type { Attachment } from './execution';
import type { Question } from '../utils/runQuestions';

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
  /** Of an interrupt: what is asked. It is open while its message is the last one and has no `closedReason`. */
  question?: Question;
  /** Why an interrupt needs no answer any more, although nobody here gave one. */
  closedReason?: string;
  /** Who goes on after the answer: an agent of a chat, or a workflow. */
  askedBy?: { agentId?: string; workflowId?: string };
  /** The record in which an interrupt is saved, with the text before it. */
  recordId?: string;
}

export interface Conversation {
  id: string;
  title: string;
  workflowId?: string;
  mode: 'manual' | 'auto';
  messages: ChatMessage[];
  createdAt: string;
  threadId?: string;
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
