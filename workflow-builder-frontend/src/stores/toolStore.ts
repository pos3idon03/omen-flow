import { create } from 'zustand';
import type { ToolResponse, TestToolResponse } from '../types/tool';
import * as toolApi from '../api/tools';

interface ToolStore {
  tools: ToolResponse[];
  loading: boolean;
  error: string | null;

  fetchTools: () => Promise<void>;
  createTool: (req: Parameters<typeof toolApi.createTool>[0]) => Promise<ToolResponse>;
  updateTool: (id: string, req: Parameters<typeof toolApi.updateTool>[1]) => Promise<void>;
  deleteTool: (id: string) => Promise<void>;
  testConnection: (id: string, apiKey?: string) => Promise<TestToolResponse>;
}

export const useToolStore = create<ToolStore>((set, get) => ({
  tools: [],
  loading: false,
  error: null,

  fetchTools: async () => {
    set({ loading: true, error: null });
    try {
      const resp = await toolApi.listTools();
      set({ tools: resp.tools, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createTool: async (req) => {
    const result = await toolApi.createTool(req);
    set({ tools: [...get().tools, result] });
    return result;
  },

  updateTool: async (id, req) => {
    await toolApi.updateTool(id, req);
    await get().fetchTools();
  },

  deleteTool: async (id) => {
    await toolApi.deleteTool(id);
    set({ tools: get().tools.filter((t) => t.id !== id) });
  },

  testConnection: async (id, apiKey) => {
    return toolApi.testToolConnection(id, apiKey);
  },
}));
