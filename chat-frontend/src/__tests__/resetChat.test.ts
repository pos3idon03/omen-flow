import { describe, it, expect, beforeEach, vi } from 'vitest';
import { useChatStore } from '../stores/chatStore';

vi.mock('../api/history', () => ({
  createConversation: vi.fn(),
  listConversations: vi.fn().mockResolvedValue([]),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn(),
  saveMessage: vi.fn(),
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

  it('clears activeConversationId and transient state', () => {
    useChatStore.setState({
      activeConversationId: 'conv-1',
      streamingContent: 'partial response...',
      activeNodeName: 'agent-1',
      activeThinking: ['thinking...'],
      activeToolCalls: ['search'],
      interruptPending: true,
      pendingRouteMatch: {
        userMessage: 'hello',
        matchedWorkflow: { id: 'wf-1', name: 'Test', description: '' },
        alternatives: [],
        rejected: false,
      },
      running: true,
    });

    useChatStore.getState().resetChat();

    const state = useChatStore.getState();
    expect(state.activeConversationId).toBeNull();
    expect(state.streamingContent).toBe('');
    expect(state.activeNodeName).toBeNull();
    expect(state.activeThinking).toEqual([]);
    expect(state.activeToolCalls).toEqual([]);
    expect(state.interruptPending).toBe(false);
    expect(state.pendingRouteMatch).toBeNull();
    expect(state.running).toBe(false);
    expect(state.controller).toBeNull();
  });

  it('aborts the active controller', () => {
    const ctrl = new AbortController();
    const abortSpy = vi.spyOn(ctrl, 'abort');
    useChatStore.setState({ controller: ctrl, activeConversationId: 'conv-1' });

    useChatStore.getState().resetChat();

    expect(abortSpy).toHaveBeenCalled();
    expect(useChatStore.getState().controller).toBeNull();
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
