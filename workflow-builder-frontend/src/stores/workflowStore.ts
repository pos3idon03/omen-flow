import { create } from 'zustand';
import type { WorkflowSummary, WorkflowDetail } from '../types/workflow';
import * as workflowApi from '../api/workflows';

interface WorkflowStore {
  workflows: WorkflowSummary[];
  currentWorkflow: WorkflowDetail | null;
  loading: boolean;
  error: string | null;

  fetchWorkflows: () => Promise<void>;
  fetchWorkflow: (id: string) => Promise<void>;
  createWorkflow: (name: string, description: string) => Promise<WorkflowSummary>;
  updateWorkflow: (id: string, name: string, description: string) => Promise<void>;
  setUseSoul: (id: string, use_soul: boolean) => Promise<void>;
  deleteWorkflow: (id: string) => Promise<void>;
  clearCurrent: () => void;
}

/** The workflow that was asked for last. A slower answer for an earlier one is dropped. */
let asked: symbol;

export const useWorkflowStore = create<WorkflowStore>((set, get) => ({
  workflows: [],
  currentWorkflow: null,
  loading: false,
  error: null,

  fetchWorkflows: async () => {
    set({ loading: true, error: null });
    try {
      const workflows = await workflowApi.listWorkflows();
      set({ workflows, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  fetchWorkflow: async (id: string) => {
    const mine = Symbol(id);
    asked = mine;
    const { currentWorkflow } = get();
    set({ loading: true, error: null, currentWorkflow: currentWorkflow?.id === id ? currentWorkflow : null });
    try {
      const workflow = await workflowApi.getWorkflow(id);
      if (asked === mine) set({ currentWorkflow: workflow, loading: false });
    } catch (err) {
      if (asked === mine) set({ error: (err as Error).message, loading: false });
    }
  },

  createWorkflow: async (name: string, description: string) => {
    const result = await workflowApi.createWorkflow({ name, description });
    set({ workflows: [...get().workflows, result] });
    return result;
  },

  updateWorkflow: async (id: string, name: string, description: string) => {
    await workflowApi.updateWorkflow(id, { name, description });
    await get().fetchWorkflows();
  },

  setUseSoul: async (id: string, use_soul: boolean) => {
    await workflowApi.updateWorkflow(id, { use_soul });
    // Not loaded again: the steps and arrows stay the same objects, so the canvas is left as it is.
    const { currentWorkflow } = get();
    if (currentWorkflow?.id === id) {
      set({ currentWorkflow: { ...currentWorkflow, state: { ...currentWorkflow.state, use_soul } } });
    }
  },

  deleteWorkflow: async (id: string) => {
    await workflowApi.deleteWorkflow(id);
    set({ workflows: get().workflows.filter((w) => w.id !== id) });
  },

  clearCurrent: () => set({ currentWorkflow: null }),
}));
