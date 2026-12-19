import type { Attachment } from './execution';
import type { Question } from '../utils/runQuestions';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system' | 'interrupt';
  content: string;
  attachments?: Attachment[];
  timestamp: string;
  workflowName?: string;
  /** How an answer came about, in one line. */
  runSummary?: string;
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
  /** The workflow that was found for the text before it. It can be chosen while its message is the last one. */
  proposal?: Proposal;
  /** Of a text that the server refused, and of the reason after it: what was open before them still is. */
  notStarted?: boolean;
  /** The row of the server that holds this message, with the text before it or the answer to it. */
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
  jobPositionId?: string;
  agentId?: string;
  conversationType?: 'workflow' | 'agent' | 'free_planning';
  /** The conversation with the plan that was made for this one. */
  planId?: string;
  /** The run at work for it, as the server has said last. */
  runningRunId?: string;
}

export interface WorkflowMatch {
  id: string;
  name: string;
  description: string;
}

export interface Proposal {
  matchedWorkflow: WorkflowMatch;
  alternatives: WorkflowMatch[];
}
