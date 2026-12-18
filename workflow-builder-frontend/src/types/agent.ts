import type { PlanStep } from '../utils/runProgress';
import type { ApprovalMetadata } from './approval';
import type { AgentConfig, RAGConfig } from './node';
import type { Attachment } from './execution';

export type { RAGConfig };

export interface StandaloneAgent {
  id: string;
  name: string;
  description: string;
  config: AgentConfig & Record<string, unknown>;
  department_id?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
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
  attachments?: Attachment[];
  created_at?: string | null;
  /** How an answer of this session came about, in one line. */
  run_summary?: string;
}

export interface AgentChatHistoryResponse {
  thread_id: string;
  messages: AgentChatMessage[];
}

export interface AgentThreadSummary {
  thread_id: string;
  last_message: string;
  last_role: string;
  last_at?: string | null;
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
  conversation_history: PlannerMessage[];
  include_tool_recommendations?: boolean;
  skip_tool_selection?: boolean;
  planner_analysis?: Record<string, unknown>;
  selected_tool_names?: string[];
}

export interface PlannerMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface PlannerRecommendedTool {
  name: string;
  description?: string;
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
    | 'done';
  phase?: 'prompt_generator' | 'analysis' | 'synthesis';
  content?: string;
  message?: string;
  analysis?: PlannerAnalysis;
  planner_analysis?: Record<string, unknown>;
  recommended_tools?: PlannerRecommendedTool[];
  selected_tool_names?: string[];
}

// Planner conversation persistence types

export interface PlannerConversationMessage {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant';
  content: string;
  message_type: string;
  metadata?: Record<string, unknown> | null;
  created_at?: string | null;
}

export interface PlannerConversation {
  id: string;
  user_id?: string | null;
  title: string;
  created_at?: string | null;
  messages: PlannerConversationMessage[];
}

export interface PlannerConversationListResponse {
  conversations: PlannerConversation[];
  total: number;
}
