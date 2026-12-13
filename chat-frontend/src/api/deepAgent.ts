import apiClient, { getAuthHeaders, refusal } from './client';
import { streamPost } from './sse';
import type { StopOutcome } from '../types/execution';

// ── Types ────────────────────────────────────────────────────────

export interface DeepAgentPlanStep {
  step_number: number;
  agent_id: string;
  agent_name: string;
  description: string;
  expected_input: string;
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
  questions?: string[];
  paused_at_step?: number;
  remaining_steps?: DeepAgentPlanStep[];
  accumulated_context?: string;
  step_count?: number;
  completed_count?: number;
  timed_out?: boolean;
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

export function streamDeepAgentPlan(
  intent: string,
  conversationHistory: { role: string; content: string }[],
  onEvent: (event: DeepAgentSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  conversationId?: string,
  agentIds?: string[],
  origin?: string,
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
  return streamPost(
    '/deep-agent/plan/stream',
    body,
    onEvent,
    onError,
    onDone,
  );
}

export function streamDeepAgentExecute(
  plan: DeepAgentPlan,
  conversationId: string,
  originalIntent: string,
  onEvent: (event: DeepAgentSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  origin?: string,
): AbortController {
  return streamPost(
    '/deep-agent/execute/stream',
    {
      plan,
      conversation_id: conversationId,
      original_intent: originalIntent,
      origin: origin || 'deep_agent',
    },
    onEvent,
    onError,
    onDone,
  );
}

export function streamDeepAgentResumeExecute(
  plan: DeepAgentPlan,
  conversationId: string,
  originalIntent: string,
  resumeFromStep: number,
  userAnswer: string,
  priorContext: string,
  onEvent: (event: DeepAgentSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  origin?: string,
): AbortController {
  return streamPost(
    '/deep-agent/execute/resume/stream',
    {
      plan,
      conversation_id: conversationId,
      original_intent: originalIntent,
      resume_from_step: resumeFromStep,
      user_answer: userAnswer,
      prior_context: priorContext,
      origin: origin || 'deep_agent',
    },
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

const SSE_MAX_RECONNECT_ATTEMPTS = 5;
const SSE_RECONNECT_BASE_DELAY_MS = 2_000;

export function subscribeDeepAgentRunEvents(
  runId: string,
  onEvent: (event: DeepAgentSSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
  /** Whether the run only waits: that can take days, and the server closes a quiet stream before. */
  isWaiting: () => boolean = () => false,
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
  let cursor = lastEventId || '';
  let reconnectAttempts = 0;

  function connectIn(ms: number) {
    setTimeout(() => {
      if (!controller.signal.aborted) connect();
    }, ms);
  }

  function connect() {
    const headers: Record<string, string> = getAuthHeaders();
    if (cursor) {
      headers['Last-Event-ID'] = cursor;
    }

    fetch(`${baseURL}/deep-agent/runs/${runId}/events`, {
      method: 'GET',
      headers,
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw await refusal(response, 'Event stream failed');
        const reader = response.body?.getReader();
        if (!reader) throw new Error('No readable stream');

        reconnectAttempts = 0;
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (line.startsWith('id: ')) {
              cursor = line.slice(4).trim();
            } else if (line.startsWith('data: ')) {
              try {
                onEvent(JSON.parse(line.slice(6)));
              } catch {
                /* skip non-JSON */
              }
            }
          }
        }
        if (isWaiting()) connectIn(SSE_RECONNECT_BASE_DELAY_MS);
        else onDone();
      })
      .catch((err) => {
        if (err.name === 'AbortError') return;
        if (err.status >= 400 && err.status < 500) {
          onError(err);
          return;
        }
        if (isWaiting()) {
          connectIn(SSE_RECONNECT_BASE_DELAY_MS);
          return;
        }

        reconnectAttempts++;
        if (reconnectAttempts <= SSE_MAX_RECONNECT_ATTEMPTS && cursor) {
          connectIn(SSE_RECONNECT_BASE_DELAY_MS * Math.pow(2, reconnectAttempts - 1));
        } else {
          onError(
            new Error(
              cursor
                ? 'The connection to the server was lost. The plan may still be at work: open it again to see how it goes on.'
                : `Event stream error: ${err.message}`,
            ),
          );
        }
      });
  }

  connect();
  return controller;
}

// ── Conversation CRUD ────────────────────────────────────────────

export async function createDeepAgentConversation(
  title = 'New Deep Agent Chat',
): Promise<DeepAgentConversation> {
  const { data } = await apiClient.post<DeepAgentConversation>(
    '/deep-agent/conversations',
    { title },
  );
  return data;
}

export async function listDeepAgentConversations(
  limit = 50,
  offset = 0,
): Promise<{ conversations: DeepAgentConversation[]; total: number }> {
  const { data } = await apiClient.get('/deep-agent/conversations', {
    params: { limit, offset },
  });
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
