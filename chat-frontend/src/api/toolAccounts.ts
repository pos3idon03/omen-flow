import apiClient from './client';

/** One OAuth tool, and whether the person who is signed in has connected their own account to it. */
export interface ToolConnection {
  tool_id: string;
  tool_name: string;
  connected: boolean;
  expires_at: string | null;
}

export async function listToolConnections(): Promise<ToolConnection[]> {
  const { data } = await apiClient.get('/tools/oauth/connections');
  return data.connections;
}

/** The address of the provider's sign-in page. */
export async function startOAuth(toolId: string): Promise<string> {
  const { data } = await apiClient.post(`/tools/${toolId}/oauth/start`, { app: 'chat' });
  return data.authorization_url;
}

/** Sends what the provider gave back. An error from the provider is refused with a readable message. */
export async function finishOAuth(
  body: { code: string; state: string } | { error: string; state: string },
): Promise<{ tool_id: string; tool_name: string }> {
  const { data } = await apiClient.post('/tools/oauth/finish', body);
  return data;
}

export async function disconnectOAuth(toolId: string): Promise<void> {
  await apiClient.delete(`/tools/${toolId}/oauth/connection`);
}
