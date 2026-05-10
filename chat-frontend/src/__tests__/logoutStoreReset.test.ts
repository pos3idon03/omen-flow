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
  fetchApprovalsCategorised: vi.fn(),
  resolveApproval: vi.fn(),
}));

vi.mock('../utils/attachmentDisplay', () => ({
  fileToDisplayAttachment: vi.fn(),
}));

import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { useApprovalStore } from '../stores/approvalStore';

describe('Logout resets all stores', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.resetAllMocks();

    useAuthStore.setState({
      accessToken: 'tok',
      user: { id: '1', username: 'u', email: 'a@b.com', platform_role: 'Viewer', workflow_access: [] },
      hydrated: true,
    });

    useChatStore.setState({
      conversations: [
        {
          id: 'conv-1',
          title: 'Old Chat',
          mode: 'manual' as const,
          messages: [{ id: 'm1', role: 'user' as const, content: 'hello', timestamp: '' }],
          createdAt: '2026-01-01T00:00:00Z',
        },
      ],
      activeConversationId: 'conv-1',
      mode: 'auto' as const,
      selectedWorkflowId: 'wf-1',
      selectedLlmConfigId: 'llm-1',
    });

    useWorkflowStore.setState({
      workflows: [{ id: 'wf-1', name: 'Bot', description: '' }],
      llmConfigs: [{ id: 'llm-1', name: 'gpt', provider: 'openai', model_name: 'gpt-4', temperature: 0.7 }],
    });

    useApprovalStore.setState({
      toGive: [{ id: 'a1' } as never],
      toReceive: [{ id: 'a2' } as never],
      done: [{ id: 'a3' } as never],
    });

    localStorage.setItem(AUTH_TOKEN_KEY, 'tok');
  });

  it('clearSession clears auth token and user', () => {
    useAuthStore.getState().clearSession();

    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(useAuthStore.getState().user).toBeNull();
    expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull();
  });

  it('clearSession resets chat store conversations', () => {
    useAuthStore.getState().clearSession();

    const chatState = useChatStore.getState();
    expect(chatState.conversations).toEqual([]);
    expect(chatState.activeConversationId).toBeNull();
    expect(chatState.selectedWorkflowId).toBeNull();
    expect(chatState.selectedLlmConfigId).toBeNull();
    expect(chatState.mode).toBe('manual');
  });

  it('clearSession resets active conversation id in store', () => {
    useAuthStore.getState().clearSession();

    expect(useChatStore.getState().activeConversationId).toBeNull();
  });

  it('clearSession resets workflow store', () => {
    useAuthStore.getState().clearSession();

    const wfState = useWorkflowStore.getState();
    expect(wfState.workflows).toEqual([]);
    expect(wfState.llmConfigs).toEqual([]);
  });

  it('clearSession resets approval store', () => {
    useAuthStore.getState().clearSession();

    const apState = useApprovalStore.getState();
    expect(apState.toGive).toEqual([]);
    expect(apState.toReceive).toEqual([]);
    expect(apState.done).toEqual([]);
  });
});
