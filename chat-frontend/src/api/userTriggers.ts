import apiClient from './client';

export type BotService = 'telegram' | 'slack';

export interface Pairing {
  /** The bot does not know its owner yet, so it answers nobody. */
  needs_pairing: boolean;
  /** A secret that works once. Whoever sends it to the bot is its owner then. Null when none works now. */
  pairing_code: string | null;
  pairing_expires_at: string | null;
  /** Telegram only: opens the bot with the code. */
  pairing_url: string | null;
}

export interface UserTriggerStatusItem extends Pairing {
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

/** Makes a new code. The one before does not work any more. */
export async function makePairingCode(service: BotService): Promise<Pairing> {
  const { data } = await apiClient.post<Pairing>(`/user-triggers/${service}/pairing-code`);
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
