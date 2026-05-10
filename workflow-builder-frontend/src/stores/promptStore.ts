import { create } from 'zustand';
import type { PromptResponse } from '../types/prompt';
import * as promptApi from '../api/prompts';

interface PromptStore {
  prompts: PromptResponse[];
  loading: boolean;
  error: string | null;

  fetchPrompts: () => Promise<void>;
  createPrompt: (req: Parameters<typeof promptApi.createPrompt>[0]) => Promise<PromptResponse>;
  updatePrompt: (id: string, req: Parameters<typeof promptApi.updatePrompt>[1]) => Promise<void>;
  deletePrompt: (id: string) => Promise<void>;
}

export const usePromptStore = create<PromptStore>((set, get) => ({
  prompts: [],
  loading: false,
  error: null,

  fetchPrompts: async () => {
    set({ loading: true, error: null });
    try {
      const resp = await promptApi.listPrompts();
      set({ prompts: resp.prompts, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createPrompt: async (req) => {
    const result = await promptApi.createPrompt(req);
    set({ prompts: [result, ...get().prompts] });
    return result;
  },

  updatePrompt: async (id, req) => {
    await promptApi.updatePrompt(id, req);
    await get().fetchPrompts();
  },

  deletePrompt: async (id) => {
    await promptApi.deletePrompt(id);
    set({ prompts: get().prompts.filter((p) => p.id !== id) });
  },
}));
