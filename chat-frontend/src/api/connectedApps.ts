import apiClient from './client';

/** An app such as Gmail that an admin has turned on, and the account that this person has connected to it. */
export interface AppAccount {
  toolkit: string;
  name: string;
  description: string;
  status: 'none' | 'active' | 'expired';
  /** Whose account it is, as the app says. */
  label: string;
  /** What agents may do there. */
  actions: string[];
}

export interface AppAccounts {
  accounts: AppAccount[];
  region: string;
  logs: '' | 'kept' | 'not_kept';
  /** False until an admin has connected the first account. */
  can_connect: boolean;
}

export async function listAppAccounts(): Promise<AppAccounts> {
  const { data } = await apiClient.get('/connected-apps/accounts');
  return data;
}

/** The address of the sign-in page. */
export async function connectApp(toolkit: string): Promise<string> {
  const { data } = await apiClient.post(`/connected-apps/${toolkit}/connect`);
  return data.authorization_url;
}

/** Sends what Composio gave back. Without a `session_uri` nothing is connected, and the server says why. */
export async function finishApp(body: { session_uri: string; failed: boolean }): Promise<{ name: string; label: string }> {
  const { data } = await apiClient.post('/connected-apps/finish', body);
  return data;
}

export async function disconnectApp(toolkit: string): Promise<void> {
  await apiClient.delete(`/connected-apps/${toolkit}/connection`);
}
