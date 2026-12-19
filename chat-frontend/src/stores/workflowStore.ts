import { create } from 'zustand';
import type { WorkflowSummary, LLMConfig } from '../types/workflow';
import { listWorkflows } from '../api/workflows';
import { listLLMConfigs } from '../api/llm';
import { onSignOut, sameSession } from './session';

interface WorkflowStore {
  workflows: WorkflowSummary[];
  llmConfigs: LLMConfig[];
  loading: boolean;

  fetchWorkflows: () => Promise<void>;
  fetchLLMConfigs: () => Promise<void>;
  reset: () => void;
}

export const useWorkflowStore = create<WorkflowStore>((set) => ({
  workflows: [],
  llmConfigs: [],
  loading: false,

  fetchWorkflows: async () => {
    const isMine = sameSession();
    set({ loading: true });
    try {
      const workflows = await listWorkflows();
      if (isMine()) set({ workflows });
    } catch {
      /* handled by api interceptor */
    } finally {
      set({ loading: false });
    }
  },

  fetchLLMConfigs: async () => {
    const isMine = sameSession();
    try {
      const llmConfigs = await listLLMConfigs();
      if (isMine()) set({ llmConfigs });
    } catch (err) {
      console.error('Failed to fetch LLM configs:', err);
    }
  },

  reset: () => {
    set({ workflows: [], llmConfigs: [], loading: false });
  },
}));

onSignOut(() => useWorkflowStore.getState().reset());
