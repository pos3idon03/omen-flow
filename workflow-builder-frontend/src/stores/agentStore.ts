import { create } from 'zustand';
import type { StandaloneAgent, CreateAgentRequest, UpdateAgentRequest } from '../types/agent';
import * as agentApi from '../api/agents';

interface AgentStore {
  agents: StandaloneAgent[];
  loading: boolean;
  error: string | null;

  fetchAgents: () => Promise<void>;
  createAgent: (req: CreateAgentRequest) => Promise<StandaloneAgent>;
  updateAgent: (id: string, req: UpdateAgentRequest) => Promise<StandaloneAgent>;
  deleteAgent: (id: string) => Promise<void>;
}

export const useAgentStore = create<AgentStore>((set, get) => ({
  agents: [],
  loading: false,
  error: null,

  fetchAgents: async () => {
    set({ loading: true, error: null });
    try {
      const resp = await agentApi.listAgents();
      set({ agents: resp.agents, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createAgent: async (req) => {
    const result = await agentApi.createAgent(req);
    set({ agents: [result, ...get().agents] });
    return result;
  },

  updateAgent: async (id, req) => {
    const result = await agentApi.updateAgent(id, req);
    set({
      agents: get().agents.map((a) => (a.id === id ? result : a)),
    });
    return result;
  },

  deleteAgent: async (id) => {
    await agentApi.deleteAgent(id);
    set({ agents: get().agents.filter((a) => a.id !== id) });
  },
}));
