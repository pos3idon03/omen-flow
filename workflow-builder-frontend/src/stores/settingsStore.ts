import { create } from 'zustand';
import type { SystemSettingsResponse, UpdateSystemSettingsRequest } from '../types/settings';
import * as settingsApi from '../api/settings';

interface SettingsStore {
  settings: SystemSettingsResponse | null;
  loading: boolean;
  error: string | null;

  fetchSettings: () => Promise<void>;
  updateSettings: (req: UpdateSystemSettingsRequest) => Promise<SystemSettingsResponse>;
}

export const useSettingsStore = create<SettingsStore>((set) => ({
  settings: null,
  loading: false,
  error: null,

  fetchSettings: async () => {
    set({ loading: true, error: null });
    try {
      const settings = await settingsApi.getSettings();
      set({ settings, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  updateSettings: async (req) => {
    const result = await settingsApi.updateSettings(req);
    set({ settings: result });
    return result;
  },
}));
