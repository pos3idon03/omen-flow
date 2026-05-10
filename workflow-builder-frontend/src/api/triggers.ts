import apiClient from './client';

export interface TriggerActionResponse {
  workflow_id: string;
  trigger_id: string;
  action: string;
  is_active: boolean;
  message: string;
}

export interface TriggerItemStatus {
  trigger_id: string;
  trigger_node_id?: string;
  trigger_service?: string;
  is_active: boolean;
  event_key?: string;
  watch_expiration?: string;
}

export interface TriggerStatusResponse {
  workflow_id: string;
  any_active: boolean;
  triggers: TriggerItemStatus[];
}

export interface BulkTriggerActionResponse {
  workflow_id: string;
  action: string;
  results: TriggerActionResponse[];
  message: string;
}

export async function activateTrigger(
  workflowId: string,
  triggerNodeId?: string,
): Promise<TriggerActionResponse> {
  const body = triggerNodeId ? { trigger_node_id: triggerNodeId } : undefined;
  const { data } = await apiClient.post(`/webhooks/${workflowId}/activate`, body);
  return data;
}

export async function activateAllTriggers(
  workflowId: string,
): Promise<BulkTriggerActionResponse> {
  const { data } = await apiClient.post(`/webhooks/${workflowId}/activate-all`);
  return data;
}

export async function deactivateTrigger(
  workflowId: string,
  triggerNodeId?: string,
): Promise<TriggerActionResponse> {
  const body = triggerNodeId ? { trigger_node_id: triggerNodeId } : undefined;
  const { data } = await apiClient.post(`/webhooks/${workflowId}/deactivate`, body);
  return data;
}

export async function deactivateAllTriggers(
  workflowId: string,
): Promise<BulkTriggerActionResponse> {
  const { data } = await apiClient.post(`/webhooks/${workflowId}/deactivate-all`);
  return data;
}

export async function getTriggerStatus(
  workflowId: string,
): Promise<TriggerStatusResponse> {
  const { data } = await apiClient.get(`/webhooks/${workflowId}/status`);
  return data;
}
