import apiClient from './client';
import type { PlannerEntry } from '../types/planner';
import type { ChangedCopy, WorkflowPlannerTalk } from '../types/workflowPlanner';

const CONVERSATIONS = '/workflow-planner/conversations';

/** Those about this saved workflow, or without one those about new workflows. */
export async function listWorkflowPlannerConversations(workflowId?: string): Promise<{ conversations: PlannerEntry[] }> {
  const { data } = await apiClient.get(CONVERSATIONS, { params: { workflow_id: workflowId } });
  return data;
}

export async function getWorkflowPlannerConversation(id: string): Promise<WorkflowPlannerTalk> {
  const { data } = await apiClient.get(`${CONVERSATIONS}/${id}`);
  return data;
}

export async function deleteWorkflowPlannerConversation(id: string): Promise<void> {
  await apiClient.delete(`${CONVERSATIONS}/${id}`);
}

/**
 * Gives a message to the planner, which works on a run. `requestId` is as in `startRun`.
 * With a `workflowId` it proposes changes of this saved workflow, and makes none.
 */
export async function startWorkflowPlanner(
  intent: string, conversationId: string | null, requestId: string, workflowId?: string,
): Promise<{ run_id: string; conversation_id: string }> {
  const { data } = await apiClient.post('/workflow-planner/start', {
    intent, conversation_id: conversationId, request_id: requestId, workflow_id: workflowId,
  });
  return data;
}

/** Another one after every saved change of the workflow. Moving a step on the canvas is none. */
export async function fingerprintOf(workflowId: string): Promise<string> {
  const { data } = await apiClient.get(`/workflow-planner/fingerprint/${workflowId}`);
  return data.fingerprint;
}

/** Makes a new workflow with the changes in this message. Refused when the saved one has changed since. */
export async function copyWithChanges(conversationId: string, messageId: string, name: string): Promise<ChangedCopy> {
  const { data } = await apiClient.post(`${CONVERSATIONS}/${conversationId}/messages/${messageId}/copy`, { name });
  return data;
}
