import apiClient from './client';
import type {
  TriggerChannel,
  CreateChannelRequest,
  UpdateChannelRequest,
  ChannelActivateResponse,
  RoutingLogListResponse,
} from '../types/channel';

export async function listChannels(): Promise<TriggerChannel[]> {
  const { data } = await apiClient.get('/channels');
  return data;
}

export async function getChannel(id: string): Promise<TriggerChannel> {
  const { data } = await apiClient.get(`/channels/${id}`);
  return data;
}

export async function createChannel(
  req: CreateChannelRequest,
): Promise<TriggerChannel> {
  const { data } = await apiClient.post('/channels', req);
  return data;
}

export async function updateChannel(
  id: string,
  req: UpdateChannelRequest,
): Promise<TriggerChannel> {
  const { data } = await apiClient.put(`/channels/${id}`, req);
  return data;
}

export async function deleteChannel(id: string): Promise<void> {
  await apiClient.delete(`/channels/${id}`);
}

export async function activateChannel(
  id: string,
): Promise<ChannelActivateResponse> {
  const { data } = await apiClient.post(`/channels/${id}/activate`);
  return data;
}

export async function deactivateChannel(
  id: string,
): Promise<ChannelActivateResponse> {
  const { data } = await apiClient.post(`/channels/${id}/deactivate`);
  return data;
}

export async function listRoutingLogs(
  limit = 50,
  offset = 0,
): Promise<RoutingLogListResponse> {
  const { data } = await apiClient.get('/channels/logs/recent', {
    params: { limit, offset },
  });
  return data;
}
