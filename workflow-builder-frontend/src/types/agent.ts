import type { PlanStep } from '../utils/runProgress';
import type { ApprovalMetadata } from './approval';
import type { AgentConfig, RAGConfig } from './node';
import type { Attachment } from './execution';
import type { ArtifactCategory } from './template';

export type { RAGConfig };

export interface StandaloneAgent {
  id: string;
  name: string;
  description: string;
  config: AgentConfig & Record<string, unknown>;
  department_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** Saved changes stay a draft until another person approves them. */
  needs_approval?: boolean;
  /** Of the saved change that no run uses yet. */
  draft_state?: DraftState | null;
}

/** An agent that may already do what a new one is wanted for. */
export interface SimilarAgent {
  id: string;
  name: string;
  description: string;
  /** What it already does of it. Null when only words were compared. */
  reason: string | null;
}

export type DraftState = 'draft' | 'waiting' | 'sent_back';

/** A saved change of an agent that no run uses yet. */
export interface AgentDraft {
  name: string;
  description: string;
  config: Record<string, unknown>;
  revision: string;
  state: DraftState;
  changed_by: string | null;
  changed_at: string;
  note: string;
  note_by: string | null;
  diff: string;
  /** Keys are not in the diff. */
  keys_changed: boolean;
  /** Why this person may not publish it. Null when they may. */
  not_publishable: string | null;
}

export interface CreateAgentRequest {
  name: string;
  description: string;
  config: Record<string, unknown>;
  department_id?: string | null;
}

export interface UpdateAgentRequest {
  name?: string;
  description?: string;
  config?: Record<string, unknown>;
  department_id?: string | null;
}

export interface AgentListResponse {
  agents: StandaloneAgent[];
  total: number;
}

export interface AgentChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  tool_calls: string[];
  /** What the person sent, or what the agent made for this answer. */
  attachments?: Attachment[] | null;
  created_at?: string | null;
  /** How an answer of this session came about, in one line. */
  run_summary?: string | null;
}

export interface AgentChatHistoryResponse {
  thread_id: string;
  messages: AgentChatMessage[];
  /** The run that is queued or at work on the thread. */
  running_run_id?: string | null;
  /** The question that the thread waits with. None while a run is at work. */
  open_question?: AgentChatEvent | null;
}

export interface AgentThreadSummary {
  thread_id: string;
  last_message: string;
  last_role: string;
  last_at?: string | null;
  /** The run that is queued or at work on the thread. */
  running_run_id?: string | null;
}

export interface AgentChatEvent {
  type: 'thread_id' | 'chunk' | 'tool_call' | 'tool_result' | 'thinking' | 'done' | 'error' | 'guard_pending' | 'interrupt' | 'terminated'
    | 'doc_progress' | 'doc_done' | 'status' | 'plan_progress';
  thread_id?: string;
  /** Of 'doc_progress' and 'doc_done': the place of the file in the message. None from an older server. */
  index?: number;
  /** Of 'doc_progress' and 'doc_done'. */
  filename?: string;
  /** Of a 'status': what the agent does now, in words for people. */
  label?: string;
  /** Of a 'status' and a 'plan_progress': the agent. */
  node?: string;
  /** Of a 'plan_progress': the whole plan of the agent. */
  steps?: PlanStep[];
  content?: string;
  name?: string;
  response?: string;
  message?: string;
  /** Of 'done', 'error' and 'terminated': the files that the run made. */
  attachments?: Attachment[] | null;
  /** Of 'done': one line about the run, as it is saved. */
  run_summary?: string | null;
  /** Of an 'error': the server has taken nothing of what was sent. */
  refused?: boolean;
  /** Which refusal an 'error' is, when it has a name. */
  code?: string;
  /** With the code 'question_not_shown': the open question, for who may read it. */
  question?: AgentChatEvent;
  /* The question (present when type is 'guard_pending' or 'interrupt') */
  notification_channel?: string;
  /** The run on whose stream the rest appears after the answer. */
  resume_run_id?: string;
  interrupted?: boolean;
  /** Names the question in the answer to it. */
  interrupt_id?: string;
  interrupt_type?: string;
  interrupt_prompt?: string;
  interrupt_node?: string;
  tool_name?: string;
  tool_args?: Record<string, string>;
  tool_display_name?: string;
  agent_name?: string;
  approval_metadata?: ApprovalMetadata;
}

export interface AgentPlannerRequest {
  intent: string;
  include_tool_recommendations?: boolean;
  selected_tool_names?: string[];
}

export interface PlannerRecommendedTool {
  name: string;
  description?: string;
  reason: string;
}

/** A stored artifact that would help the agent. */
export interface PlannerRecommendedArtifact {
  id: string;
  name: string;
  category: ArtifactCategory;
  reason: string;
}

export interface PlannerAnalysis {
  failure_points: string[];
  logic_archetype: string;
  negative_constraints: string[];
  sop_considerations?: {
    error_recovery: string[];
    branching_logic: string[];
    termination_conditions: string[];
  };
  persona_traits?: string[];
  success_metrics?: string[];
}

export interface AgentPlannerStreamEvent {
  type:
    | 'phase_start'
    | 'phase_update'
    | 'phase_done'
    | 'awaiting_tool_selection'
    | 'result'
    | 'error'
    | 'terminated'
    | 'done';
  phase?: 'prompt_generator' | 'analysis' | 'synthesis';
  content?: string;
  message?: string;
  analysis?: PlannerAnalysis;
  recommended_tools?: PlannerRecommendedTool[];
  /** Older conversations have none. */
  recommended_artifacts?: PlannerRecommendedArtifact[] | null;
}

/** The tools that the planner proposes, while the person has not chosen. */
export type PlannerToolSelection = Pick<
  AgentPlannerStreamEvent, 'message' | 'recommended_tools' | 'recommended_artifacts' | 'analysis'
>;

// Planner conversation persistence types

export interface PlannerConversationMessage {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant';
  content: string;
  message_type: string;
  /** `type` is what came of a run. Older messages have none. */
  metadata?: Pick<AgentPlannerStreamEvent, 'recommended_tools' | 'recommended_artifacts' | 'analysis'> & {
    type?: 'tool_selection' | 'result' | 'error' | 'stopped';
  } | null;
  created_at?: string | null;
}

export interface PlannerConversation {
  id: string;
  user_id?: string | null;
  title: string;
  created_at?: string | null;
  messages: PlannerConversationMessage[];
  /** The run that is queued or at work for it. */
  running_run_id?: string | null;
  tool_selection?: PlannerToolSelection | null;
}

export interface PlannerConversationListResponse {
  conversations: PlannerConversation[];
  total: number;
}
