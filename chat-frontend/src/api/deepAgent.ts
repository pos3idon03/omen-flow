import apiClient from './client';
import { followEvents, streamPost } from './sse';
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
}

export interface DeepAgentPlan {
  reasoning: string;
  steps: DeepAgentPlanStep[];
}

export interface StartDeepAgentRunResponse {
  run_id: string;
  status: string;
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
  /** Older events have plain strings. */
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
}

export interface DeepAgentConversation {
  id: string;
  user_id?: string;
  title: string;
  status: string;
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
  conversationId?: string;
  agentIds?: string[];
  origin?: string;
  /** Files of the message. The server keeps them for each step of the plan. */
  attachments?: Attachment[];
}

export function streamDeepAgentPlan(
  intent: string,
  conversationHistory: { role: string; content: string }[],
  onEvent: (event: DeepAgentSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  { conversationId, agentIds, origin, attachments }: PlanOptions = {},
): AbortController {
  const body: Record<string, unknown> = {
    intent,
    conversation_history: conversationHistory,
    conversation_id: conversationId,
    origin: origin || 'deep_agent',
  };
  if (agentIds && agentIds.length > 0) {
    body.agent_ids = agentIds;
  }
  if (attachments && attachments.length > 0) {
    body.attachments = attachments;
  }
  return streamPost(
    '/deep-agent/plan/stream',
    body,
    onEvent,
    onError,
    onDone,
  );
}

// ── Queue-based durable runs ─────────────────────────────────────

export async function startDeepAgentRun(
  plan: DeepAgentPlan,
  conversationId: string,
  originalIntent: string,
  origin?: string,
): Promise<StartDeepAgentRunResponse> {
  const { data } = await apiClient.post<StartDeepAgentRunResponse>(
    '/deep-agent/runs/start',
    {
      plan,
      conversation_id: conversationId,
      original_intent: originalIntent,
      origin: origin || 'deep_agent',
    },
  );
  return data;
}

export async function resumeDeepAgentRun(
  plan: DeepAgentPlan,
  conversationId: string,
  originalIntent: string,
  resumeFromStep: number,
  userAnswer: string,
  priorContext: string,
  origin?: string,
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

/** Shows a plan that is at work, until its last event or until it asks the person. */
export function subscribeDeepAgentRunEvents(
  runId: string,
  onEvent: (event: DeepAgentSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
  /** Whether the run only waits: that can take days, and the server closes a quiet stream before. */
  isWaiting?: () => boolean,
): AbortController {
  return followEvents<DeepAgentSSEEvent>(`/deep-agent/runs/${runId}/events`, {
    onEvent,
    onError,
    onDone,
    isLast: (event) => isLastEvent(event.type) || event.type === 'execution_paused',
    lastEventId,
    isWaiting,
    lost: 'The connection to the server was lost. The plan may still be at work: open it again to see how it goes on.',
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

export async function deleteDeepAgentConversation(id: string): Promise<void> {
  await apiClient.delete(`/deep-agent/conversations/${id}`);
}

export async function saveDeepAgentMessage(
  conversationId: string,
  role: string,
  content: string,
  messageType = 'message',
  metadata?: Record<string, unknown>,
): Promise<DeepAgentMessage> {
  const { data } = await apiClient.post<DeepAgentMessage>(
    `/deep-agent/conversations/${conversationId}/messages`,
    { role, content, message_type: messageType, metadata },
  );
  return data;
}
