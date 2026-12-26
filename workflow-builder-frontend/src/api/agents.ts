import apiClient from './client';
import type { StartRunResponse } from './runs';
import type {
  StandaloneAgent,
  AgentListResponse,
  CreateAgentRequest,
  UpdateAgentRequest,
  AgentChatHistoryResponse,
  AgentThreadSummary,
  AgentPlannerRequest,
  PlannerConversation,
  PlannerConversationListResponse,
} from '../types/agent';
import type { ApprovalDecision } from '../types/approval';
import type { Uses } from '../types/uses';
import type { Attachment } from '../types/execution';

export async function listAgents(): Promise<AgentListResponse> {
  const { data } = await apiClient.get('/agents');
  return data;
}

export async function getAgent(id: string): Promise<StandaloneAgent> {
  const { data } = await apiClient.get(`/agents/${id}`);
  return data;
}

/** The steps of workflows that are linked to it. */
export async function usesOfAgent(id: string): Promise<Uses> {
  const { data } = await apiClient.get(`/agents/${id}/uses`);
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

/** Gives a message to an agent, which works on a run. `requestId` is as in `startRun`. */
export async function startAgentRun(
  agentId: string,
  message: string,
  threadId: string | null,
  attachments: Attachment[],
  requestId?: string,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>(`/agents/${agentId}/chat/start`, {
    message, thread_id: threadId, attachments, request_id: requestId,
  });
  return data;
}

/** Answers the question `interruptId`, which is on the screen. The rest is on a new run. */
export async function resumeAgentRun(
  agentId: string,
  threadId: string,
  decision: ApprovalDecision,
  feedback?: string,
  interruptId?: string,
  requestId?: string,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>(`/agents/${agentId}/chat/${threadId}/resume`, {
    decision, feedback, interrupt_id: interruptId, request_id: requestId,
  });
  return data;
}

// ── Planner ───────────────────────────────────────────────────────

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

export async function deletePlannerConversation(
  conversationId: string,
): Promise<void> {
  await apiClient.delete(`/agents/planner/conversations/${conversationId}`);
}

/** Gives a wish, or the tools that were chosen for the last one, to the planner, which works on a run. `requestId` is as in `startRun`. */
export async function startAgentPlanner(
  request: AgentPlannerRequest, conversationId: string | null, requestId: string,
): Promise<{ run_id: string; conversation_id: string }> {
  const { data } = await apiClient.post('/agents/planner/start', {
    ...request, conversation_id: conversationId, request_id: requestId,
  });
  return data;
}
