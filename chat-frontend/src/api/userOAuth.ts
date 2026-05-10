import apiClient from './client';

export interface OAuthConnection {
  source_tool: string;
  label: string;
  integration_id: string;
  connected: boolean;
  connected_at?: string;
}

export interface NangoAuthStartResponse {
  session_token: string;
}

export interface NangoSaveConnectionResponse {
  connected: boolean;
  connection_id: string;
}

export async function getNangoStatus(): Promise<OAuthConnection[]> {
  const { data } = await apiClient.get<OAuthConnection[]>('/tools/nango/auth/status');
  return data;
}

export async function nangoAuthStart(
  sourceTool: string,
): Promise<NangoAuthStartResponse> {
  const { data } = await apiClient.post<NangoAuthStartResponse>(
    '/tools/nango/auth/start',
    { source_tool: sourceTool },
  );
  return data;
}

export async function nangoSaveConnection(
  sourceTool: string,
  connectionId: string,
): Promise<NangoSaveConnectionResponse> {
  const { data } = await apiClient.post<NangoSaveConnectionResponse>(
    '/tools/nango/auth/save-connection',
    { source_tool: sourceTool, connection_id: connectionId },
  );
  return data;
}

export async function nangoDisconnect(sourceTool: string): Promise<void> {
  await apiClient.delete(`/tools/nango/auth/${encodeURIComponent(sourceTool)}`);
}
