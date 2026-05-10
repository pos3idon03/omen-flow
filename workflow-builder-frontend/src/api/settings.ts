import apiClient from './client';
import type {
  SystemSettingsResponse,
  UpdateSystemSettingsRequest,
} from '../types/settings';

export async function getSettings(): Promise<SystemSettingsResponse> {
  const { data } = await apiClient.get('/settings');
  return data;
}

export async function updateSettings(
  req: UpdateSystemSettingsRequest
): Promise<SystemSettingsResponse> {
  const { data } = await apiClient.put('/settings', req);
  return data;
}
