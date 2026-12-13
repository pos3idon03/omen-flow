import apiClient from './client';
import { streamPost } from './sse';
import type {
  StandaloneAgent,
  AgentListResponse,
  CreateAgentRequest,
  UpdateAgentRequest,
  AgentChatHistoryResponse,
  AgentChatEvent,
  AgentThreadSummary,
  AgentPlannerRequest,
  AgentPlannerStreamEvent,
  PlannerConversation,
  PlannerConversationListResponse,
  PlannerConversationMessage,
} from '../types/agent';
import type { Attachment } from '../types/execution';

export async function listAgents(): Promise<AgentListResponse> {
  const { data } = await apiClient.get('/agents');
  return data;
}

export async function getAgent(id: string): Promise<StandaloneAgent> {
  const { data } = await apiClient.get(`/agents/${id}`);
  return data;
}

export async function createAgent(req: CreateAgentRequest): Promise<StandaloneAgent> {
  const { data } = await apiClient.post('/agents', req);
  return data;
}

export async function updateAgent(
  id: string,
  req: UpdateAgentRequest,
): Promise<StandaloneAgent> {
  const { data } = await apiClient.put(`/agents/${id}`, req);
  return data;
}

export async function deleteAgent(id: string): Promise<void> {
  await apiClient.delete(`/agents/${id}`);
}

export async function getChatHistory(
  agentId: string,
  threadId: string,
): Promise<AgentChatHistoryResponse> {
  const { data } = await apiClient.get(
    `/agents/${agentId}/chat/${threadId}/history`,
  );
  return data;
}

export async function listChatThreads(
  agentId: string,
): Promise<AgentThreadSummary[]> {
  const { data } = await apiClient.get(`/agents/${agentId}/chat/threads`);
  return data.threads;
}

export async function deleteChatThread(
  agentId: string,
  threadId: string,
): Promise<void> {
  await apiClient.delete(`/agents/${agentId}/chat/${threadId}`);
}

export function streamAgentChat(
  agentId: string,
  message: string,
  threadId: string | null,
  attachments: Attachment[],
  onEvent: (event: AgentChatEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
): AbortController {
  const body = { message, thread_id: threadId, attachments };
  return streamPost(`/agents/${agentId}/chat/stream`, body, onEvent, onError, onDone, 'Agent chat stream failed');
}

/** Answers the question `interruptId`, which is on the screen. */
export function resumeAgentChat(
  agentId: string,
  threadId: string,
  decision: 'approved' | 'rejected',
  feedback: string | undefined,
  onEvent: (event: AgentChatEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  interruptId?: string,
): AbortController {
  const body = { decision, feedback, interrupt_id: interruptId };
  return streamPost(`/agents/${agentId}/chat/${threadId}/resume`, body, onEvent, onError, onDone, 'Agent resume stream failed');
}

// ── Planner conversation persistence ──────────────────────────────

export async function createPlannerConversation(
  title = 'New Planner Chat',
): Promise<PlannerConversation> {
  const { data } = await apiClient.post('/agents/planner/conversations', { title });
  return data;
}

export async function listPlannerConversations(): Promise<PlannerConversationListResponse> {
  const { data } = await apiClient.get('/agents/planner/conversations');
  return data;
}

export async function getPlannerConversation(
  conversationId: string,
): Promise<PlannerConversation> {
  const { data } = await apiClient.get(`/agents/planner/conversations/${conversationId}`);
  return data;
}

export async function updatePlannerConversation(
  conversationId: string,
  updates: { title?: string },
): Promise<PlannerConversation> {
  const { data } = await apiClient.patch(
    `/agents/planner/conversations/${conversationId}`,
    updates,
  );
  return data;
}

export async function deletePlannerConversation(
  conversationId: string,
): Promise<void> {
  await apiClient.delete(`/agents/planner/conversations/${conversationId}`);
}

export async function savePlannerMessage(
  conversationId: string,
  msg: { role: string; content: string; message_type?: string; metadata?: Record<string, unknown> },
): Promise<PlannerConversationMessage> {
  const { data } = await apiClient.post(
    `/agents/planner/conversations/${conversationId}/messages`,
    msg,
  );
  return data;
}

// ── Planner streaming ─────────────────────────────────────────────

export function streamAgentPlanner(
  request: AgentPlannerRequest,
  onEvent: (event: AgentPlannerStreamEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
): AbortController {
  return streamPost('/agents/planner/stream', { ...request }, onEvent, onError, onDone, 'Agent planner stream failed');
}
