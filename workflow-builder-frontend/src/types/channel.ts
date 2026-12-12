export type ChannelType = 'telegram' | 'slack';

export interface SetupUrls {
  events: string;
  interactivity: string;
}

export interface TriggerChannel {
  id: string;
  channel_type: ChannelType;
  name: string;
  /** Never holds a secret, only `<field>_set`. */
  config: Record<string, unknown>;
  is_shared: boolean;
  llm_config_id: string | null;
  is_active: boolean;
  /** Slack only, and only for builders once the bot was connected. */
  setup_urls: SetupUrls | null;
  created_at: string;
  updated_at: string | null;
}

export interface CreateChannelRequest {
  channel_type: ChannelType;
  name: string;
  config: Record<string, unknown>;
  llm_config_id?: string | null;
}

export interface UpdateChannelRequest {
  name?: string;
  config?: Record<string, unknown>;
  llm_config_id?: string;
}

export interface ChannelActivateResponse {
  id: string;
  is_active: boolean;
  message: string;
  setup_urls?: SetupUrls | null;
}

export interface RoutingLog {
  id: string;
  channel_id: string | null;
  channel_type: string;
  incoming_message: string;
  sender_info: Record<string, unknown>;
  matched_workflows: Array<{ workflow_id: string; name: string }>;
  results: Array<{ workflow_id: string; response: string; status: string }>;
  created_at: string;
}

export interface RoutingLogListResponse {
  logs: RoutingLog[];
  total: number;
}
