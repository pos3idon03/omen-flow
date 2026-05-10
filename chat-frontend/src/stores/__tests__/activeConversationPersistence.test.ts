import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useChatStore, setChatNavigate, clearChatNavigate } from '../chatStore';
import * as historyApi from '../../api/history';

vi.mock('../../api/history', () => ({
  createConversation: vi.fn(),
  listConversations: vi.fn(),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn(),
  saveMessage: vi.fn(),
}));

vi.mock('../../api/chat', () => ({
  streamChatRoute: vi.fn(),
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../../api/runs', () => ({
  startRun: vi.fn(),
  resumeRun: vi.fn(),
  subscribeRunEvents: vi.fn(),
  terminateRun: vi.fn(),
  getRunStatus: vi.fn(),
}));

describe('chatStore active conversation (URL-driven)', () => {
  const mockNavigate = vi.fn();

  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    setChatNavigate(mockNavigate);
    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      mode: 'manual',
      selectedWorkflowId: null,
      selectedLlmConfigId: null,
      running: false,
      uploading: false,
      streamingContent: '',
      activeNodeName: null,
      activeThinking: [],
      activeToolCalls: [],
      controller: null,
      loadingHistory: false,
      hasMore: {},
      interruptPending: false,
      pendingRouteMatch: null,
    });
  });

  afterEach(() => {
    clearChatNavigate();
  });

  it('sets activeConversationId when switching conversation', async () => {
    useChatStore.setState({
      conversations: [
        {
          id: 'conv-1',
          title: 'Chat',
          mode: 'manual',
          messages: [],
          createdAt: '2026-01-01T00:00:00Z',
        },
      ],
    });

    vi.mocked(historyApi.fetchMessages).mockResolvedValue({ messages: [], has_more: false });
    await useChatStore.getState().switchConversation('conv-1');

    expect(useChatStore.getState().activeConversationId).toBe('conv-1');
  });

  it('does not persist active conversation to localStorage', async () => {
    useChatStore.setState({
      conversations: [
        {
          id: 'conv-1',
          title: 'Chat',
          mode: 'manual',
          messages: [],
          createdAt: '2026-01-01T00:00:00Z',
        },
      ],
    });

    vi.mocked(historyApi.fetchMessages).mockResolvedValue({ messages: [], has_more: false });
    await useChatStore.getState().switchConversation('conv-1');

    expect(localStorage.getItem('chat-active-conversation-id')).toBeNull();
  });

  it('hydrate loads conversations but does not auto-select from localStorage', async () => {
    localStorage.setItem('chat-active-conversation-id', 'conv-1');
    vi.mocked(historyApi.listConversations).mockResolvedValue([
      {
        id: 'conv-1',
        title: 'Saved chat',
        mode: 'manual',
        workflow_id: null,
        thread_id: null,
        created_at: '2026-01-01T00:00:00Z',
      },
    ]);

    await useChatStore.getState().hydrate();

    expect(useChatStore.getState().conversations).toHaveLength(1);
    expect(useChatStore.getState().activeConversationId).toBeNull();
  });

  it('navigates to /chat/:id when creating a conversation', async () => {
    vi.mocked(historyApi.createConversation).mockResolvedValue({
      id: 'new-conv',
      title: 'New Chat',
      mode: 'manual',
      workflow_id: null,
      thread_id: null,
      created_at: '2026-01-01T00:00:00Z',
    });

    await useChatStore.getState().createConversation();

    expect(mockNavigate).toHaveBeenCalledWith('/chat/new-conv');
    expect(useChatStore.getState().activeConversationId).toBe('new-conv');
  });

  it('navigates to /chat when resetting chat', () => {
    useChatStore.setState({ activeConversationId: 'conv-1' });

    useChatStore.getState().resetChat();

    expect(mockNavigate).toHaveBeenCalledWith('/chat');
    expect(useChatStore.getState().activeConversationId).toBeNull();
  });

  it('navigates to /chat when deleting the active conversation', async () => {
    useChatStore.setState({
      conversations: [
        { id: 'conv-1', title: 'Chat', mode: 'manual', messages: [], createdAt: '2026-01-01T00:00:00Z' },
      ],
      activeConversationId: 'conv-1',
    });

    vi.mocked(historyApi.deleteConversation).mockResolvedValue(undefined);
    await useChatStore.getState().deleteConversation('conv-1');

    expect(mockNavigate).toHaveBeenCalledWith('/chat');
    expect(useChatStore.getState().activeConversationId).toBeNull();
  });

  it('does not navigate when deleting a non-active conversation', async () => {
    useChatStore.setState({
      conversations: [
        { id: 'conv-1', title: 'Chat 1', mode: 'manual', messages: [], createdAt: '2026-01-01T00:00:00Z' },
        { id: 'conv-2', title: 'Chat 2', mode: 'manual', messages: [], createdAt: '2026-01-02T00:00:00Z' },
      ],
      activeConversationId: 'conv-1',
    });

    vi.mocked(historyApi.deleteConversation).mockResolvedValue(undefined);
    await useChatStore.getState().deleteConversation('conv-2');

    expect(mockNavigate).not.toHaveBeenCalled();
    expect(useChatStore.getState().activeConversationId).toBe('conv-1');
  });
});
