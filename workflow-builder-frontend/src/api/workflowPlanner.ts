import apiClient from './client';
import type { PlannerEntry } from '../types/planner';
import type { WorkflowPlannerTalk } from '../types/workflowPlanner';

const CONVERSATIONS = '/workflow-planner/conversations';

export async function listWorkflowPlannerConversations(): Promise<{ conversations: PlannerEntry[] }> {
  const { data } = await apiClient.get(CONVERSATIONS);
  return data;
}

export async function getWorkflowPlannerConversation(id: string): Promise<WorkflowPlannerTalk> {
  const { data } = await apiClient.get(`${CONVERSATIONS}/${id}`);
  return data;
}

export async function deleteWorkflowPlannerConversation(id: string): Promise<void> {
  await apiClient.delete(`${CONVERSATIONS}/${id}`);
}

/** Gives a message to the planner, which works on a run. `requestId` is as in `startRun`. */
export async function startWorkflowPlanner(
  intent: string, conversationId: string | null, requestId: string,
): Promise<{ run_id: string; conversation_id: string }> {
  const { data } = await apiClient.post('/workflow-planner/start', {
    intent, conversation_id: conversationId, request_id: requestId,
  });
  return data;
}
