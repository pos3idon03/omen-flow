import apiClient from './client';

export type BotService = 'telegram' | 'slack';

export interface UserTriggerStatusItem {
  service: string;
  is_active: boolean;
  channel_id: string | null;
  /** A bot is stored and its secrets can be read. It can still be switched off. */
  connected: boolean;
  /** Slack only, once Slack has confirmed the bot. */
  bot_name: string | null;
  team_name: string | null;
  /** Slack only: the addresses that its owner pastes into the Slack app. */
  setup_urls: { events: string; interactivity: string } | null;
}

export interface BotSecrets {
  bot_token?: string;
  signing_secret?: string;
}

export async function getTriggerStatus(): Promise<{ triggers: UserTriggerStatusItem[] }> {
  const { data } = await apiClient.get<{ triggers: UserTriggerStatusItem[] }>('/user-triggers/status');
  return data;
}

/** Connects a bot, gives it new secrets, or switches a stored one on when none are sent. */
export async function activateTrigger(
  service: BotService,
  secrets: BotSecrets,
): Promise<UserTriggerStatusItem> {
  const { data } = await apiClient.post<UserTriggerStatusItem>(`/user-triggers/${service}/activate`, secrets);
  return data;
}

export async function deactivateTrigger(
  service: BotService,
): Promise<Pick<UserTriggerStatusItem, 'channel_id' | 'service' | 'is_active'>> {
  const { data } = await apiClient.post(`/user-triggers/${service}/deactivate`);
  return data;
}

export async function deleteTrigger(service: BotService): Promise<void> {
  await apiClient.delete(`/user-triggers/${service}`);
}
