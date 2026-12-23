import { create } from 'zustand';

export interface Toast {
  id: string;
  message: string;
  type: 'success' | 'error' | 'info';
}

/** Also a phone on its side and an upright tablet: the menus would leave too little there. */
const MOBILE_QUERY = '(max-width: 767px), (pointer: coarse) and (max-width: 1023px)';

interface UIStore {
  sidebarOpen: boolean;
  isMobile: boolean;
  toasts: Toast[];

  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  addToast: (message: string, type: Toast['type']) => void;
  removeToast: (id: string) => void;
  hydrateMobile: () => () => void;
}

let toastCounter = 0;

export const useUIStore = create<UIStore>((set, get) => ({
  sidebarOpen: true,
  isMobile: typeof window !== 'undefined' && window.matchMedia(MOBILE_QUERY).matches,
  toasts: [],

  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),
  setSidebarOpen: (open) => set({ sidebarOpen: open }),

  addToast: (message, type) => {
    if (get().toasts.some((t) => t.type === 'error' && type === 'error' && t.message === message)) return;
    const id = `toast-${++toastCounter}`;
    set({ toasts: [...get().toasts, { id, message, type }] });
    // An error stays until it is dismissed.
    if (type !== 'error') setTimeout(() => get().removeToast(id), 4000);
  },

  removeToast: (id) => {
    set({ toasts: get().toasts.filter((t) => t.id !== id) });
  },

  hydrateMobile: () => {
    const mql = window.matchMedia(MOBILE_QUERY);
    const handler = (e: MediaQueryListEvent) => {
      set({ isMobile: e.matches });
      if (e.matches) set({ sidebarOpen: false });
    };
    mql.addEventListener('change', handler);
    set({ isMobile: mql.matches });
    if (mql.matches) set({ sidebarOpen: false });
    return () => mql.removeEventListener('change', handler);
  },
}));
