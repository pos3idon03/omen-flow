import { describe, it, expect, beforeEach, vi } from 'vitest';
import { AUTH_TOKEN_KEY } from '../constants/auth';

vi.mock('../api/auth', () => ({
  fetchMe: vi.fn(),
  login: vi.fn(),
  signup: vi.fn(),
}));

vi.mock('../api/chat', () => ({
  streamChatRoute: vi.fn(),
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn(),
  resumeRun: vi.fn(),
  subscribeRunEvents: vi.fn(),
  terminateRun: vi.fn(),
  getRunStatus: vi.fn(),
}));

vi.mock('../api/history', () => ({
  createConversation: vi.fn(),
  listConversations: vi.fn(),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn(),
  saveMessage: vi.fn(),
}));

vi.mock('../api/workflows', () => ({
  listWorkflows: vi.fn(),
}));

vi.mock('../api/llm', () => ({
  listLLMConfigs: vi.fn(),
}));

vi.mock('../api/approvals', () => ({
  listApprovals: vi.fn(),
  resolveApproval: vi.fn(),
}));

vi.mock('../utils/attachmentDisplay', () => ({
  fileToDisplayAttachment: vi.fn(),
}));

import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { useApprovalStore } from '../stores/approvalStore';
import * as authApi from '../api/auth';

const mockUser = {
  id: '1',
  username: 'u',
  email: 'a@b.com',
  platform_role: 'Viewer' as const,
  workflow_access: [],
};

describe('AuthStore', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.resetAllMocks();
    useAuthStore.setState({
      accessToken: null,
      user: null,
      hydrated: false,
      unreachable: false,
    });
  });

  it('session writes token on setSession', () => {
    useAuthStore.getState().setSession('tok', mockUser);
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('tok');
    expect(useAuthStore.getState().accessToken).toBe('tok');
  });

  it('clearSession removes token and resets all stores', () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'x');
    useAuthStore.setState({ accessToken: 'x', user: null });

    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'X', mode: 'manual' as const, messages: [], createdAt: '' }],
      activeConversationId: 'c1',
    });
    useWorkflowStore.setState({
      workflows: [{ id: 'wf-1', name: 'W', description: '' }],
    });
    useApprovalStore.setState({
      toGive: [{ id: 'a1' } as never],
    });

    useAuthStore.getState().clearSession();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull();
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(useChatStore.getState().conversations).toEqual([]);
    expect(useWorkflowStore.getState().workflows).toEqual([]);
    expect(useApprovalStore.getState().toGive).toEqual([]);
  });

  it('hydrateFromStorage replaces token when /me returns a fresh one', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
      access_token: 'fresh-token',
    });

    await useAuthStore.getState().hydrateFromStorage();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('fresh-token');
    expect(useAuthStore.getState().accessToken).toBe('fresh-token');
    expect(useAuthStore.getState().user).toEqual(mockUser);
    expect(useAuthStore.getState().hydrated).toBe(true);
  });

  it('hydrateFromStorage keeps old token when /me returns no fresh token', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
    });

    await useAuthStore.getState().hydrateFromStorage();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('old-token');
    expect(useAuthStore.getState().accessToken).toBe('old-token');
    expect(useAuthStore.getState().user).toEqual(mockUser);
  });

  it('refreshMe replaces token when /me returns a fresh one', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    useAuthStore.setState({ accessToken: 'old-token' });
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
      access_token: 'refreshed-token',
    });

    await useAuthStore.getState().refreshMe();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('refreshed-token');
    expect(useAuthStore.getState().accessToken).toBe('refreshed-token');
    expect(useAuthStore.getState().user).toEqual(mockUser);
  });

  it('refreshMe keeps old token when /me returns no fresh token', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'old-token');
    useAuthStore.setState({ accessToken: 'old-token' });
    vi.mocked(authApi.fetchMe).mockResolvedValue({
      user: mockUser,
    });

    await useAuthStore.getState().refreshMe();

    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('old-token');
    expect(useAuthStore.getState().accessToken).toBe('old-token');
  });

  it.each([
    ['the network', undefined], ['the server', 503], ['another refusal', 429],
  ])('keeps the session and the saved runs when the first question fails: %s', async (_what, status) => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
    localStorage.setItem('chat-active-run', '[{"runId":"r"}]');
    vi.mocked(authApi.fetchMe).mockRejectedValue(Object.assign(new Error('x'), { status }));
    await useAuthStore.getState().hydrateFromStorage();
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBe('tok');
    expect(localStorage.getItem('chat-active-run')).toBe('[{"runId":"r"}]');
    expect(useAuthStore.getState()).toMatchObject({ accessToken: 'tok', hydrated: false, unreachable: true });

    vi.mocked(authApi.fetchMe).mockResolvedValue({ user: mockUser as never });
    await useAuthStore.getState().hydrateFromStorage();
    expect(useAuthStore.getState()).toMatchObject({ user: mockUser, hydrated: true, unreachable: false });
  });

  it.each([401, 403])('signs out and forgets the saved runs on %s', async (status) => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
    localStorage.setItem('chat-active-run', '[{"runId":"r"}]');
    vi.mocked(authApi.fetchMe).mockRejectedValue(Object.assign(new Error('x'), { status }));
    await useAuthStore.getState().hydrateFromStorage();
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull();
    expect(localStorage.getItem('chat-active-run')).toBeNull();
    expect(useAuthStore.getState()).toMatchObject({ accessToken: null, user: null, hydrated: true });
  });

  it('goes on with the person that is known when a later question fails', async () => {
    localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
    useAuthStore.setState({ user: mockUser as never, accessToken: 'tok', hydrated: true });
    vi.mocked(authApi.fetchMe).mockRejectedValue(new Error('Network Error'));
    await useAuthStore.getState().hydrateFromStorage();
    expect(useAuthStore.getState()).toMatchObject({ user: mockUser, hydrated: true, unreachable: false });
  });
});
