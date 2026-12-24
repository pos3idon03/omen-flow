import apiClient from './client';
import type {
  SoulDraft,
  SoulDraftRequest,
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

/** The next answer of the Soul Agent. It saves nothing, and the server keeps no conversation. */
export async function draftSoul(req: SoulDraftRequest, signal: AbortSignal): Promise<SoulDraft> {
  const { data } = await apiClient.post('/settings/soul/draft', req, { signal });
  return data;
}
