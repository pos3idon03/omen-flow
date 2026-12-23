import { create } from 'zustand';
import { listApprovals, resolveApproval as apiResolve } from '../api/approvals';
import type { Approval } from '../types/approval';
import { isExpired } from '../utils/closedQuestion';
import { onSignOut } from './session';

interface ApprovalStore {
  toGive: Approval[];
  toReceive: Approval[];
  done: Approval[];
  loading: boolean;
  error: string | null;

  fetchApprovals: () => Promise<void>;
  resolveApproval: (id: string, decision: 'approved' | 'rejected', feedback?: string) => Promise<Approval>;

  getToGive: (limit?: number) => Approval[];
  getToReceive: (limit?: number) => Approval[];
  getDonePreview: (limit?: number) => Approval[];
  getApproved: (limit?: number) => Approval[];
  getRejected: (limit?: number) => Approval[];
  reset: () => void;
}

/** Counts the requests for the lists, and the sign-outs. Only the reply to the latest request is shown. */
let latest = 0;

export const useApprovalStore = create<ApprovalStore>((set, get) => ({
  toGive: [],
  toReceive: [],
  done: [],
  loading: false,
  error: null,

  fetchApprovals: async () => {
    latest += 1;
    const mine = latest;
    set({ loading: true });
    try {
      const data = await listApprovals();
      if (mine !== latest) return;
      set({
        error: null,
        toGive: data.to_give,
        toReceive: data.to_receive,
        done: data.done,
      });
    } catch (err) {
      if (mine === latest) set({ error: err instanceof Error ? err.message : 'Failed to load approvals' });
    } finally {
      if (mine === latest) set({ loading: false });
    }
  },

  resolveApproval: async (id, decision, feedback?) => {
    const resolved = await apiResolve(id, decision, feedback);
    await get().fetchApprovals();
    return resolved;
  },

  getToGive: (limit) => {
    const items = get().toGive;
    return limit ? items.slice(0, limit) : items;
  },

  getToReceive: (limit) => {
    const items = get().toReceive;
    return limit ? items.slice(0, limit) : items;
  },

  getDonePreview: (limit) => {
    const items = get().done;
    return limit ? items.slice(0, limit) : items;
  },

  getApproved: (limit) => {
    const items = get().done.filter((a) => a.status === 'approved');
    return limit ? items.slice(0, limit) : items;
  },

  getRejected: (limit) => {
    const items = get().done.filter((a) => a.status === 'rejected' && !isExpired(a));
    return limit ? items.slice(0, limit) : items;
  },

  reset: () => {
    latest += 1;
    set({ toGive: [], toReceive: [], done: [], loading: false, error: null });
  },
}));

onSignOut(() => useApprovalStore.getState().reset());
