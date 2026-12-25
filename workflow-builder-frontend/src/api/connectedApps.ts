import apiClient from './client';

export type LogsChoice = 'kept' | 'not_kept';

export interface AppAction {
  slug: string;
  label: string;
  /** `writes` asks a person first unless a builder turns that off for a step, `always_asks` does always. */
  kind: 'reads' | 'writes' | 'always_asks';
  chosen: boolean;
}

export interface ConnectedApp {
  toolkit: string;
  name: string;
  description: string;
  enabled: boolean;
  /** An admin has added it from Composio's list. The others come with the installation. */
  added: boolean;
  connected_people: number;
  actions: AppAction[];
}

/** An app of Composio's list that can be added. */
export interface AvailableApp {
  toolkit: string;
  name: string;
  description: string;
  actions_count: number;
}

export interface OfferedAction extends AppAction {
  description: string;
}

/** What an added app, or one that can be added, has at Composio now. */
export interface AppOffer {
  toolkit: string;
  name: string;
  description: string;
  actions: OfferedAction[];
  /** The rights that a person is asked for at the sign-in. */
  scopes: string[];
}

export interface ConnectedApps {
  /** Whether this installation has a key of Composio. */
  available: boolean;
  region: string;
  /** To be entered in Composio's settings, so that it checks who signed in. */
  verifier_address: string;
  logs: '' | LogsChoice;
  logs_by: string;
  logs_at: string | null;
  /** Whether an account was connected with that check, so that everybody can connect. */
  checked: boolean;
  apps: ConnectedApp[];
}

export async function listConnectedApps(): Promise<ConnectedApps> {
  const { data } = await apiClient.get('/connected-apps');
  return data;
}

export async function sayLogs(logs: LogsChoice): Promise<void> {
  await apiClient.put('/connected-apps/logs', { logs });
}

export async function listAvailableApps(search: string, signal?: AbortSignal): Promise<AvailableApp[]> {
  const { data } = await apiClient.get('/connected-apps/available', { params: { search }, signal });
  return data.apps;
}

export async function getAppOffer(toolkit: string, signal?: AbortSignal): Promise<AppOffer> {
  const { data } = await apiClient.get(`/connected-apps/${toolkit}/actions`, { signal });
  return data;
}

export async function getAppScopes(toolkit: string, signal?: AbortSignal): Promise<string[]> {
  const { data } = await apiClient.get(`/connected-apps/${toolkit}/scopes`, { signal });
  return data.scopes;
}

export async function saveAppScopes(toolkit: string, scopes: string[]): Promise<void> {
  await apiClient.put(`/connected-apps/${toolkit}/scopes`, { scopes });
}

/**
 * Turns the app on with these actions, or changes the actions of one that is on. Without `scopes` a new app gets
 * the default of Composio, and one that is on keeps its own.
 */
export async function turnOnApp(toolkit: string, actions: string[], scopes?: string[]): Promise<void> {
  await apiClient.put(`/connected-apps/${toolkit}`, { actions, scopes });
}

export async function turnOffApp(toolkit: string): Promise<void> {
  await apiClient.delete(`/connected-apps/${toolkit}`);
}
