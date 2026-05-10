import { create } from 'zustand';
import type { OperationalRole, OperationalRoleMember } from '../api/operationalRoles';
import * as api from '../api/operationalRoles';

export type { OperationalRole, OperationalRoleMember };

interface RolesStore {
  operationalRoles: OperationalRole[];
  loading: boolean;

  fetchOperationalRoles: () => Promise<void>;
  createOperationalRole: (name: string, description: string) => Promise<OperationalRole>;
  deleteOperationalRole: (id: string) => Promise<void>;
  updateOperationalRole: (id: string, updates: { name?: string; description?: string }) => Promise<void>;
  addMember: (roleId: string, userId: string, username: string, email: string) => Promise<void>;
  removeMember: (roleId: string, memberId: string) => Promise<void>;
}

export const useRolesStore = create<RolesStore>()((set, get) => ({
  operationalRoles: [],
  loading: false,

  fetchOperationalRoles: async () => {
    set({ loading: true });
    try {
      const roles = await api.listOperationalRoles();
      set({ operationalRoles: roles });
    } finally {
      set({ loading: false });
    }
  },

  createOperationalRole: async (name, description) => {
    const role = await api.createOperationalRole(name, description);
    set((s) => ({ operationalRoles: [...s.operationalRoles, role] }));
    return role;
  },

  deleteOperationalRole: async (id) => {
    await api.deleteOperationalRole(id);
    set((s) => ({
      operationalRoles: s.operationalRoles.filter((r) => r.id !== id),
    }));
  },

  updateOperationalRole: async (id, updates) => {
    const updated = await api.updateOperationalRole(id, updates);
    set((s) => ({
      operationalRoles: s.operationalRoles.map((r) => (r.id === id ? updated : r)),
    }));
  },

  addMember: async (roleId, userId, username, email) => {
    const member = await api.addMember(roleId, userId, username, email);
    set((s) => ({
      operationalRoles: s.operationalRoles.map((r) =>
        r.id === roleId ? { ...r, members: [...r.members, member] } : r,
      ),
    }));
  },

  removeMember: async (roleId, memberId) => {
    await api.removeMember(roleId, memberId);
    set((s) => ({
      operationalRoles: s.operationalRoles.map((r) =>
        r.id === roleId
          ? { ...r, members: r.members.filter((m) => m.id !== memberId) }
          : r,
      ),
    }));
  },
}));
