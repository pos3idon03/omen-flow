import apiClient from './client';

export interface AgentAccessRow {
  id: string;
  user_id: string;
  agent_id: string;
  username: string;
  email: string;
  created_at?: string;
}

export interface AgentAccessListResponse {
  accesses: AgentAccessRow[];
  total: number;
}

export async function listAgentAccess(): Promise<AgentAccessRow[]> {
  const { data } = await apiClient.get<AgentAccessListResponse>('/agent-access');
  return data.accesses;
}

export async function listUserAgentAccess(userId: string): Promise<AgentAccessRow[]> {
  const { data } = await apiClient.get<AgentAccessListResponse>(
    `/agent-access/user/${userId}`,
  );
  return data.accesses;
}

export async function syncUserAgentAccess(
  userId: string,
  agents: { agent_id: string; agent_name: string }[],
  username: string = '',
  email: string = '',
): Promise<AgentAccessRow[]> {
  const { data } = await apiClient.put<AgentAccessListResponse>(
    `/agent-access/user/${userId}`,
    { agents, username, email },
  );
  return data.accesses;
}

export async function grantAccess(
  userId: string,
  agentId: string,
  username: string = '',
  email: string = '',
): Promise<AgentAccessRow> {
  const { data } = await apiClient.post<AgentAccessRow>('/agent-access', {
    user_id: userId,
    agent_id: agentId,
    username,
    email,
  });
  return data;
}

export async function revokeAccess(accessId: string): Promise<void> {
  await apiClient.delete(`/agent-access/${accessId}`);
}
