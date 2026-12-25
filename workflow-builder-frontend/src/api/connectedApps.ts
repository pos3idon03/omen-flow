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
  connected_people: number;
  actions: AppAction[];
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

/** Turns the app on with these actions, or changes the actions of one that is on. */
export async function turnOnApp(toolkit: string, actions: string[]): Promise<void> {
  await apiClient.put(`/connected-apps/${toolkit}`, { actions });
}

export async function turnOffApp(toolkit: string): Promise<void> {
  await apiClient.delete(`/connected-apps/${toolkit}`);
}
