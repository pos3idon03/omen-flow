import { create } from 'zustand';
import type { RAGStore, RAGStoreDetail } from '../types/rag';
import * as ragApi from '../api/rag';

interface RAGStoreState {
  stores: RAGStore[];
  allStores: RAGStore[];
  currentStore: RAGStoreDetail | null;
  loading: boolean;
  error: string | null;

  fetchStores: () => Promise<void>;
  fetchAllStores: () => Promise<void>;
  fetchStore: (id: string) => Promise<void>;
  createStore: (req: {
    name: string;
    description: string;
    mode?: 'vector' | 'graph';
    config: Record<string, unknown>;
  }) => Promise<RAGStoreDetail>;
  updateStore: (
    id: string,
    req: { name?: string; description?: string; config?: Record<string, unknown> },
  ) => Promise<void>;
  deleteStore: (id: string) => Promise<void>;
  setCurrentStore: (store: RAGStoreDetail | null) => void;
  clearError: () => void;
}

/** The knowledge base that was asked for last. A slower answer for an earlier one is dropped. */
let asked: symbol;

export const useRAGStore = create<RAGStoreState>((set, get) => ({
  stores: [],
  allStores: [],
  currentStore: null,
  loading: false,
  error: null,

  fetchStores: async () => {
    set({ loading: true, error: null });
    try {
      const stores = await ragApi.listRAGStores();
      set({ stores, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  fetchAllStores: async () => {
    try {
      const allStores = await ragApi.listRAGStores({ include_thread_scoped: true });
      set({ allStores });
    } catch {
      // allStores is best-effort; errors don't block the UI
    }
  },

  fetchStore: async (id: string) => {
    const mine = Symbol(id);
    asked = mine;
    const { currentStore } = get();
    set({ loading: true, error: null, currentStore: currentStore?.id === id ? currentStore : null });
    try {
      const store = await ragApi.getRAGStore(id);
      if (asked === mine) set({ currentStore: store, loading: false });
    } catch (err) {
      if (asked === mine) set({ error: (err as Error).message, loading: false });
    }
  },

  createStore: async (req) => {
    const result = await ragApi.createRAGStore(req);
    set({ stores: [...get().stores, result] });
    return result;
  },

  updateStore: async (id, req) => {
    await ragApi.updateRAGStore(id, req);
    await get().fetchStore(id);
  },

  deleteStore: async (id) => {
    await ragApi.deleteRAGStore(id);
    set({ stores: get().stores.filter((s) => s.id !== id) });
    if (get().currentStore?.id === id) {
      set({ currentStore: null });
    }
  },

  setCurrentStore: (store) => set({ currentStore: store }),
  clearError: () => set({ error: null }),
}));
