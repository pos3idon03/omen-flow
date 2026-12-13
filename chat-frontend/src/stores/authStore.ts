import { create } from 'zustand';
import { AUTH_TOKEN_KEY } from '../constants/auth';
import type { TokenUser } from '../api/auth';
import * as authApi from '../api/auth';
import { forgetEnd, forgetKept, noteEnd } from '../utils/signInEnd';
import { useChatStore } from './chatStore';
import { useBotStore } from './botStore';
import { useWorkflowStore } from './workflowStore';
import { useApprovalStore } from './approvalStore';
import { useDeepAgentStore } from './deepAgentStore';
import { endSession } from './session';

interface AuthState {
  accessToken: string | null;
  user: TokenUser | null;
  hydrated: boolean;
  /** The server did not say who this is. The person stays signed in, and can ask again. */
  unreachable: boolean;
  setSession: (accessToken: string, user: TokenUser) => void;
  clearSession: () => void;
  hydrateFromStorage: () => Promise<void>;
  refreshMe: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  accessToken: null,
  user: null,
  hydrated: false,
  unreachable: false,

  setSession: (accessToken, user) => {
    localStorage.setItem(AUTH_TOKEN_KEY, accessToken);
    forgetEnd(user.id);
    set({ accessToken, user });
  },

  clearSession: () => {
    localStorage.removeItem(AUTH_TOKEN_KEY);
    forgetKept();
    endSession();
    set({ accessToken: null, user: null });
    useDeepAgentStore.getState().clear();
    useChatStore.getState().clearAll();
    useWorkflowStore.getState().reset();
    useApprovalStore.getState().reset();
    useBotStore.getState().reset();
  },

  hydrateFromStorage: async () => {
    const token = localStorage.getItem(AUTH_TOKEN_KEY);
    set({ accessToken: token, unreachable: false });
    if (token) {
      try {
        const { user, access_token } = await authApi.fetchMe();
        const effectiveToken = access_token ?? token;
        if (access_token) localStorage.setItem(AUTH_TOKEN_KEY, access_token);
        set({ user, accessToken: effectiveToken, hydrated: true });
      } catch (err) {
        const { status } = err as { status?: number };
        if (status === 401 || status === 403) {
          // With the saved runs: the next person to sign in can be another one.
          get().clearSession();
          noteEnd();
          set({ hydrated: true });
        } else {
          const isKnown = !!get().user;
          set({ hydrated: isKnown, unreachable: !isKnown });
        }
      }
    } else {
      set({ hydrated: true });
    }
  },

  refreshMe: async () => {
    const token = localStorage.getItem(AUTH_TOKEN_KEY);
    if (!token) {
      set({ user: null });
      return;
    }
    const { user, access_token } = await authApi.fetchMe();
    // Signed out, or somebody else signed in, while this was on its way.
    if (localStorage.getItem(AUTH_TOKEN_KEY) !== token) return;
    const effectiveToken = access_token ?? token;
    if (access_token) localStorage.setItem(AUTH_TOKEN_KEY, access_token);
    set({ user, accessToken: effectiveToken });
  },
}));
