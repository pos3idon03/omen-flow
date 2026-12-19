import { describe, it, expect, beforeEach, vi } from 'vitest';
import { useChatStore } from '../stores/chatStore';

vi.mock('../api/history', () => ({
  createConversation: vi.fn(),
  listConversations: vi.fn().mockResolvedValue([]),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn(),
}));

vi.mock('../api/chat', () => ({
  streamChatRoute: vi.fn(),
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  startRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn(),
  resumeRun: vi.fn(),
  followRun: vi.fn(),
  terminateRun: vi.fn(),
  getRunStatus: vi.fn(),
}));

describe('chatStore.resetChat', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      mode: 'auto',
      selectedWorkflowId: null,
      selectedLlmConfigId: null,
      running: false,
      uploading: false,
      activeNodeName: null,
      loadingHistory: false,
      hasMore: {},
    });
  });

  it('clears activeConversationId and transient state', () => {
    useChatStore.setState({
      activeConversationId: 'conv-1',
      activeNodeName: 'agent-1',
      running: true,
    });

    useChatStore.getState().resetChat();

    const state = useChatStore.getState();
    expect(state.activeConversationId).toBeNull();
    expect(state.activeNodeName).toBeNull();
    expect(state.running).toBe(false);
  });

  it('preserves the conversations list', () => {
    const conversations = [
      {
        id: 'conv-1',
        title: 'First chat',
        mode: 'auto' as const,
        messages: [{ id: 'm1', role: 'user' as const, content: 'hi', timestamp: '' }],
        createdAt: '2026-01-01',
      },
      {
        id: 'conv-2',
        title: 'Second chat',
        mode: 'manual' as const,
        messages: [],
        createdAt: '2026-01-02',
      },
    ];
    useChatStore.setState({ conversations, activeConversationId: 'conv-1' });

    useChatStore.getState().resetChat();

    expect(useChatStore.getState().conversations).toEqual(conversations);
    expect(useChatStore.getState().activeConversationId).toBeNull();
  });
});
