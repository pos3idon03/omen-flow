import { create } from 'zustand';
import type { JobPosition } from '../types/jobPosition';
import * as jobPositionApi from '../api/jobPositions';

interface JobPositionStore {
  jobPositions: JobPosition[];
  loading: boolean;
  error: string | null;

  fetchJobPositions: (departmentId?: string) => Promise<void>;
  createJobPosition: (
    req: Parameters<typeof jobPositionApi.createJobPosition>[0],
  ) => Promise<JobPosition>;
  updateJobPosition: (
    id: string,
    req: Parameters<typeof jobPositionApi.updateJobPosition>[1],
  ) => Promise<void>;
  deleteJobPosition: (id: string) => Promise<void>;
  setWorkflows: (id: string, workflowIds: string[]) => Promise<void>;
  setAgents: (id: string, agentIds: string[]) => Promise<void>;
}

export const useJobPositionStore = create<JobPositionStore>((set, get) => ({
  jobPositions: [],
  loading: false,
  error: null,

  fetchJobPositions: async (departmentId?: string) => {
    set({ loading: true, error: null });
    try {
      const resp = await jobPositionApi.listJobPositions(departmentId);
      set({ jobPositions: resp.job_positions, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createJobPosition: async (req) => {
    const result = await jobPositionApi.createJobPosition(req);
    set({ jobPositions: [...get().jobPositions, result] });
    return result;
  },

  updateJobPosition: async (id, req) => {
    await jobPositionApi.updateJobPosition(id, req);
    await get().fetchJobPositions();
  },

  deleteJobPosition: async (id) => {
    await jobPositionApi.deleteJobPosition(id);
    set({ jobPositions: get().jobPositions.filter((jp) => jp.id !== id) });
  },

  setWorkflows: async (id, workflowIds) => {
    await jobPositionApi.setPositionWorkflows(id, { workflow_ids: workflowIds });
    await get().fetchJobPositions();
  },

  setAgents: async (id, agentIds) => {
    await jobPositionApi.setPositionAgents(id, { agent_ids: agentIds });
    await get().fetchJobPositions();
  },
}));
