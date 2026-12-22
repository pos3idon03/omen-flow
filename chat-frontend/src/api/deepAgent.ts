import apiClient from './client';
import { followEvents, type Connection } from './sse';
import type { Attachment, StopOutcome } from '../types/execution';
import { isLastEvent } from '../utils/runQuestions';

// ── Types ────────────────────────────────────────────────────────

export interface DeepAgentPlanStep {
  step_number: number;
  agent_id: string;
  agent_name: string;
  description: string;
  expected_input: string;
  /** What the step gets beyond the tools of its agent. Older plans do not have it. */
  tools?: { id: string; name: string }[];
  /** The skills of the library that the step gets beyond its agent's own. Older plans do not have them. */
  skills?: { id: string; name: string }[];
}

export interface DeepAgentPlan {
  reasoning: string;
  steps: DeepAgentPlanStep[];
}

export interface StartDeepAgentRunResponse {
  run_id: string;
  status: string;
  /** The row of the chat that the plan is for. */
  message_id?: string | null;
}

export interface DeepAgentRunStatusResponse {
  run_id: string;
  status: string;
  last_event_id?: string;
  last_event?: DeepAgentSSEEvent;
}

/** A question of a clarification. Without options only a free answer fits. */
export interface ClarifyingQuestion {
  question: string;
  options: string[];
  /** More than one option may be chosen. */
  multi_select: boolean;
}

export interface DeepAgentSSEEvent {
  type:
    | 'planning'
    | 'plan'
    | 'clarification'
    | 'error'
    | 'done'
    | 'step_start'
    | 'step_done'
    | 'step_error'
    | 'step_clarification'
    | 'execution_paused'
    | 'chunk'
    | 'tool_call'
    | 'tool_result'
    | 'status'
    | 'terminated';
  plan?: DeepAgentPlan;
  content?: string;
  message?: string;
  summary?: string;
  step?: number;
  agent_name?: string;
  description?: string;
  result?: string;
  raw_output?: string;
  name?: string;
  /** Of a `status`: what the agent of the step does now. */
  label?: string;
  /** As the server sends them: older ones are plain strings or lack multi_select. Read through toQuestions. */
  questions?: Array<Partial<ClarifyingQuestion> | string>;
  paused_at_step?: number;
  remaining_steps?: DeepAgentPlanStep[];
  accumulated_context?: string;
  step_count?: number;
  completed_count?: number;
  /** Of a `step_done`: the agent did nothing for a while, so the step ended with what it had said. */
  went_idle?: boolean;
  /** Of a `step_clarification`: a reviewer answers the agent of this step, and the same run goes on. */
  waits_for_reviewer?: { agent_id: string; thread_id: string };
  /** Of the end of a step, or of its question: the files that it has made. Its saved message has them in its metadata. */
  attachments?: Attachment[];
}

export interface DeepAgentConversation {
  id: string;
  user_id?: string;
  title: string;
  status: string;
  /** The planning or the run of a plan that is queued or at work. None while one waits for a reviewer. */
  running_run_id?: string | null;
  created_at?: string;
  messages: DeepAgentMessage[];
}

export interface DeepAgentMessage {
  id: string;
  conversation_id: string;
  role: string;
  content: string;
  message_type: string;
  metadata?: Record<string, unknown>;
  created_at?: string;
}

// ── Plan / Execute streaming ─────────────────────────────────────

export interface PlanOptions {
  agentIds?: string[];
  origin?: string;
  /** Files of the message. The server keeps them for each step of the plan. */
  attachments?: Attachment[];
  /** It asks for changes of the plan that waits. */
  isFeedback?: boolean;
  /** The chat that the plan is for. The server keeps the message there too, with the plan. */
  chatConversationId?: string;
}

/** Says something in the conversation, which a plan is made for on a run. The server knows what was said before. */
export async function startPlanning(
  conversationId: string, text: string, requestId: string, { agentIds, origin, attachments, isFeedback, chatConversationId }: PlanOptions = {},
): Promise<StartDeepAgentRunResponse> {
  const { data } = await apiClient.post<StartDeepAgentRunResponse>('/deep-agent/plan/start', {
    intent: text,
    conversation_id: conversationId,
    request_id: requestId,
    origin: origin || 'deep_agent',
    ...(isFeedback ? { message_type: 'plan_feedback' } : {}),
    ...(agentIds?.length ? { agent_ids: agentIds } : {}),
    ...(attachments?.length ? { attachments } : {}),
    ...(chatConversationId ? { chat_conversation_id: chatConversationId } : {}),
  });
  return data;
}

// ── Queue-based durable runs ─────────────────────────────────────

export async function startDeepAgentRun(
  plan: DeepAgentPlan,
  conversationId: string,
  originalIntent: string,
  origin: string | undefined,
  requestId: string,
): Promise<StartDeepAgentRunResponse> {
  const { data } = await apiClient.post<StartDeepAgentRunResponse>(
    '/deep-agent/runs/start',
    {
      plan,
      conversation_id: conversationId,
      original_intent: originalIntent,
      origin: origin || 'deep_agent',
      request_id: requestId,
    },
  );
  return data;
}

/** `askedBy` is the run whose question the person has seen: the server takes the answer for no other one. */
export async function resumeDeepAgentRun(
  plan: DeepAgentPlan,
  conversationId: string,
  originalIntent: string,
  resumeFromStep: number,
  userAnswer: string,
  priorContext: string,
  origin: string | undefined,
  requestId: string,
  askedBy?: string,
): Promise<StartDeepAgentRunResponse> {
  const { data } = await apiClient.post<StartDeepAgentRunResponse>(
    '/deep-agent/runs/resume',
    {
      plan,
      conversation_id: conversationId,
      original_intent: originalIntent,
      resume_from_step: resumeFromStep,
      user_answer: userAnswer,
      prior_context: priorContext,
      origin: origin || 'deep_agent',
      request_id: requestId,
      asked_by: askedBy,
    },
  );
  return data;
}

export async function getDeepAgentRunStatus(
  runId: string,
): Promise<DeepAgentRunStatusResponse> {
  const { data } = await apiClient.get<DeepAgentRunStatusResponse>(
    `/deep-agent/runs/${runId}/status`,
  );
  return data;
}

export async function terminateDeepAgentRun(
  runId: string,
): Promise<{ terminated: boolean; run_id: string; message: string; outcome: StopOutcome }> {
  const { data } = await apiClient.post(`/deep-agent/runs/${runId}/terminate`);
  return data;
}

/** Shows a planning or a plan at work from its first event on, until its last one or until it asks the person. */
export function subscribeDeepAgentRunEvents(
  runId: string,
  onEvent: (event: DeepAgentSSEEvent, id?: string) => void,
  onError: (err: Error) => void,
  onConnection: (connection: Connection) => void,
): AbortController {
  return followEvents<DeepAgentSSEEvent>(`/deep-agent/runs/${runId}/events`, {
    onEvent,
    onError,
    onDone: () => {},
    isLast: (event) => isLastEvent(event.type) || event.type === 'execution_paused',
    onConnection,
  });
}

// ── Conversation CRUD ────────────────────────────────────────────

export async function createDeepAgentConversation(
  title = 'New complex task',
): Promise<DeepAgentConversation> {
  const { data } = await apiClient.post<DeepAgentConversation>(
    '/deep-agent/conversations',
    { title },
  );
  return data;
}

export async function getDeepAgentConversation(
  id: string,
): Promise<DeepAgentConversation> {
  const { data } = await apiClient.get<DeepAgentConversation>(
    `/deep-agent/conversations/${id}`,
  );
  return data;
}

/** The newest plans that are being made or carried out, by their conversation. The list of threads does not say it. */
export async function listRunningPlans(): Promise<Map<string, string>> {
  const { data } = await apiClient.get<{ conversations: DeepAgentConversation[] }>('/deep-agent/conversations', { params: { limit: 200 } });
  return new Map(data.conversations.flatMap((c) => (c.running_run_id ? [[c.id, c.running_run_id] as const] : [])));
}

export async function deleteDeepAgentConversation(id: string): Promise<void> {
  await apiClient.delete(`/deep-agent/conversations/${id}`);
}

/** The person does not want the plan that waits. */
export async function dismissDeepAgentPlan(conversationId: string): Promise<void> {
  await apiClient.post(`/deep-agent/conversations/${conversationId}/messages`, {
    role: 'system', content: 'Plan dismissed.', message_type: 'message', metadata: { type: 'plan_dismissed' },
  });
}
