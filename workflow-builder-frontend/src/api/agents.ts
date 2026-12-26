import apiClient from './client';
import type { StartRunResponse } from './runs';
import type {
  StandaloneAgent,
  AgentDraft,
  SimilarAgent,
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

/** Those that may already do this. Empty when none does. */
export async function findSimilarAgents(text: string): Promise<SimilarAgent[]> {
  const { data } = await apiClient.post<{ agents: SimilarAgent[] }>('/agents/similar', { text });
  return data.agents;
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

/** Only an Admin can turn it off. */
export async function setApproval(id: string, needs_approval: boolean): Promise<StandaloneAgent> {
  const { data } = await apiClient.put(`/agents/${id}/approval`, { needs_approval });
  return data;
}

export async function getDraft(id: string): Promise<AgentDraft> {
  const { data } = await apiClient.get(`/agents/${id}/draft`);
  return data;
}

export async function askForApproval(id: string, note: string): Promise<StandaloneAgent> {
  const { data } = await apiClient.post(`/agents/${id}/draft/ask`, { note });
  return data;
}

/** `revision` is that of the draft that the person has seen. The server refuses another one. */
export async function publishDraft(id: string, revision: string): Promise<StandaloneAgent> {
  const { data } = await apiClient.post(`/agents/${id}/draft/publish`, { revision });
  return data;
}

export async function sendDraftBack(id: string, revision: string, note: string): Promise<StandaloneAgent> {
  const { data } = await apiClient.post(`/agents/${id}/draft/send-back`, { revision, note });
  return data;
}

export async function discardDraft(id: string, revision: string): Promise<StandaloneAgent> {
  const { data } = await apiClient.post(`/agents/${id}/draft/discard`, { revision });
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
  /** A new thread tests the draft. */
  withDraft = false,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>(`/agents/${agentId}/chat/start`, {
    message, thread_id: threadId, attachments, request_id: requestId, ...(withDraft && { with_draft: true }),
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
