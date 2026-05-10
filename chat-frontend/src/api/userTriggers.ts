import apiClient from './client';

export interface UserTriggerStatusItem {
  service: string;
  is_active: boolean;
  channel_id: string | null;
  connected: boolean;
}

export interface UserTriggerStatusResponse {
  triggers: UserTriggerStatusItem[];
}

export interface ActivateUserTriggerRequest {
  bot_token?: string;
  llm_config_id?: string;
}

export interface ActivateUserTriggerResponse {
  channel_id: string;
  service: string;
  is_active: boolean;
}

export interface DeactivateUserTriggerResponse {
  channel_id: string;
  service: string;
  is_active: boolean;
}

export async function getTriggerStatus(): Promise<UserTriggerStatusResponse> {
  const { data } = await apiClient.get<UserTriggerStatusResponse>(
    '/user-triggers/status',
  );
  return data;
}

export async function activateTrigger(
  service: string,
  body?: ActivateUserTriggerRequest,
): Promise<ActivateUserTriggerResponse> {
  const { data } = await apiClient.post<ActivateUserTriggerResponse>(
    `/user-triggers/${encodeURIComponent(service)}/activate`,
    body ?? {},
  );
  return data;
}

export async function deactivateTrigger(
  service: string,
): Promise<DeactivateUserTriggerResponse> {
  const { data } = await apiClient.post<DeactivateUserTriggerResponse>(
    `/user-triggers/${encodeURIComponent(service)}/deactivate`,
  );
  return data;
}
