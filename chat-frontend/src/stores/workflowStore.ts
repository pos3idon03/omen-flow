import { create } from 'zustand';
import type { WorkflowSummary, LLMConfig } from '../types/workflow';
import { listWorkflows } from '../api/workflows';
import { listLLMConfigs } from '../api/llm';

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
    set({ loading: true });
    try {
      const workflows = await listWorkflows();
      set({ workflows });
    } catch {
      /* handled by api interceptor */
    } finally {
      set({ loading: false });
    }
  },

  fetchLLMConfigs: async () => {
    try {
      const llmConfigs = await listLLMConfigs();
      set({ llmConfigs });
    } catch (err) {
      console.error('Failed to fetch LLM configs:', err);
    }
  },

  reset: () => {
    set({ workflows: [], llmConfigs: [], loading: false });
  },
}));
