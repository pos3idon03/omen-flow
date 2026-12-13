import { create } from 'zustand';
import type { LLMConfigResponse } from '../types/llm';
import * as llmApi from '../api/llm';

interface LLMStore {
  configs: LLMConfigResponse[];
  loading: boolean;
  /** Whether `configs` has come from the server, so that one that is not in it does not exist. */
  loaded: boolean;
  error: string | null;

  fetchConfigs: () => Promise<void>;
  createConfig: (req: Parameters<typeof llmApi.createLLMConfig>[0]) => Promise<LLMConfigResponse>;
  updateConfig: (id: string, req: Parameters<typeof llmApi.updateLLMConfig>[1]) => Promise<void>;
  deleteConfig: (id: string) => Promise<void>;
  testConnection: (id: string) => Promise<{ status: string; latency_ms: number; message: string }>;
}

export const useLLMStore = create<LLMStore>((set, get) => ({
  configs: [],
  loading: false,
  loaded: false,
  error: null,

  fetchConfigs: async () => {
    set({ loading: true, error: null });
    try {
      const configs = await llmApi.listLLMConfigs();
      set({ configs, loading: false, loaded: true });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createConfig: async (req) => {
    const result = await llmApi.createLLMConfig(req);
    set({ configs: [...get().configs, result] });
    return result;
  },

  updateConfig: async (id, req) => {
    await llmApi.updateLLMConfig(id, req);
    await get().fetchConfigs();
  },

  deleteConfig: async (id) => {
    await llmApi.deleteLLMConfig(id);
    set({ configs: get().configs.filter((c) => c.id !== id) });
  },

  testConnection: async (id) => {
    const result = await llmApi.testLLMConnection(id);
    return {
      status: result.status,
      latency_ms: result.latency_ms,
      message: result.message,
    };
  },
}));
