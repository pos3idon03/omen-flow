import { create } from 'zustand';
import type {
  TriggerChannel,
  CreateChannelRequest,
  UpdateChannelRequest,
  RoutingLog,
} from '../types/channel';
import * as channelApi from '../api/channels';

interface ChannelStore {
  channels: TriggerChannel[];
  routingLogs: RoutingLog[];
  routingLogsTotal: number;
  routingLogsError: string | null;
  loading: boolean;
  error: string | null;

  fetchChannels: () => Promise<void>;
  createChannel: (req: CreateChannelRequest) => Promise<TriggerChannel>;
  updateChannel: (id: string, req: UpdateChannelRequest) => Promise<void>;
  deleteChannel: (id: string) => Promise<void>;
  /** Resolves to the connected channel, or undefined when the list could not be read again. */
  activateChannel: (id: string) => Promise<TriggerChannel | undefined>;
  deactivateChannel: (id: string) => Promise<void>;
  fetchRoutingLogs: (limit?: number, offset?: number) => Promise<void>;
}

export const useChannelStore = create<ChannelStore>((set, get) => ({
  channels: [],
  routingLogs: [],
  routingLogsTotal: 0,
  routingLogsError: null,
  loading: false,
  error: null,

  fetchChannels: async () => {
    set({ loading: true, error: null });
    try {
      const channels = await channelApi.listChannels();
      set({ channels, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createChannel: async (req) => {
    const result = await channelApi.createChannel(req);
    set({ channels: [...get().channels, result] });
    return result;
  },

  updateChannel: async (id, req) => {
    await channelApi.updateChannel(id, req);
    await get().fetchChannels();
  },

  deleteChannel: async (id) => {
    await channelApi.deleteChannel(id);
    set({ channels: get().channels.filter((c) => c.id !== id) });
  },

  activateChannel: async (id) => {
    await channelApi.activateChannel(id);
    await get().fetchChannels();
    return get().channels.find((c) => c.id === id && c.is_active);
  },

  deactivateChannel: async (id) => {
    await channelApi.deactivateChannel(id);
    await get().fetchChannels();
  },

  fetchRoutingLogs: async (limit = 50, offset = 0) => {
    try {
      const resp = await channelApi.listRoutingLogs(limit, offset);
      set({ routingLogs: resp.logs, routingLogsTotal: resp.total, routingLogsError: null });
    } catch (err) {
      set({ routingLogsError: (err as Error).message });
    }
  },
}));
