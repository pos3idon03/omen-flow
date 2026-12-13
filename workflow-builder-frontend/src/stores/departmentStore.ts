import { create } from 'zustand';
import type { Department } from '../types/department';
import * as departmentApi from '../api/departments';

interface DepartmentStore {
  departments: Department[];
  loading: boolean;
  error: string | null;

  fetchDepartments: () => Promise<void>;
  createDepartment: (req: Parameters<typeof departmentApi.createDepartment>[0]) => Promise<Department>;
  updateDepartment: (id: string, req: Parameters<typeof departmentApi.updateDepartment>[1]) => Promise<void>;
  deleteDepartment: (id: string) => Promise<void>;
}

export const useDepartmentStore = create<DepartmentStore>((set, get) => ({
  departments: [],
  loading: false,
  error: null,

  fetchDepartments: async () => {
    set({ loading: true, error: null });
    try {
      const resp = await departmentApi.listDepartments();
      if (!Array.isArray(resp?.departments)) throw new Error('The server sent no list of departments.');
      set({ departments: resp.departments, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createDepartment: async (req) => {
    const result = await departmentApi.createDepartment(req);
    set({ departments: [...get().departments, result] });
    return result;
  },

  updateDepartment: async (id, req) => {
    await departmentApi.updateDepartment(id, req);
    await get().fetchDepartments();
  },

  deleteDepartment: async (id) => {
    await departmentApi.deleteDepartment(id);
    set({ departments: get().departments.filter((d) => d.id !== id) });
  },
}));
