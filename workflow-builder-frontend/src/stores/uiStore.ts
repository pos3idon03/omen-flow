import { create } from 'zustand';

export interface Toast {
  id: string;
  message: string;
  type: 'success' | 'error' | 'info';
}

interface UIStore {
  sidebarOpen: boolean;
  toasts: Toast[];

  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  addToast: (message: string, type: Toast['type']) => void;
  removeToast: (id: string) => void;
}

let toastCounter = 0;

export const useUIStore = create<UIStore>((set, get) => ({
  // In a narrower window the names would take the place of the canvas.
  sidebarOpen: window.innerWidth >= 1280,
  toasts: [],

  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),
  setSidebarOpen: (open) => set({ sidebarOpen: open }),

  addToast: (message, type) => {
    const id = `toast-${++toastCounter}`;
    set({ toasts: [...get().toasts, { id, message, type }] });
    // Long enough to read it.
    setTimeout(() => get().removeToast(id), Math.max(4000, message.length * 60));
  },

  removeToast: (id) => {
    set({ toasts: get().toasts.filter((t) => t.id !== id) });
  },
}));
