import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

vi.mock('../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn(),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  saveMessage: vi.fn().mockResolvedValue({}),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn(),
  resumeRun: vi.fn(),
  getRunStatus: vi.fn(),
  terminateRun: vi.fn(),
  subscribeRunEvents: vi.fn().mockReturnValue(new AbortController()),
}));

vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../api/observability', () => ({
  fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({ avg_duration_ms: 0, sample_count: 0 }),
}));

vi.mock('../api/evaluations', () => ({
  pollEvaluation: vi.fn().mockResolvedValue(null),
}));

import { useChatStore } from '../stores/chatStore';
import { listConversations } from '../api/history';

describe('hydrate preserves in-memory messages', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      running: false,
      runStartedAt: null,
      controller: null,
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
      completionData: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
    });
  });

  it('preserves existing messages when hydrating conversations from API', async () => {
    const userMsg = { id: 'u1', role: 'user', content: 'Hello world', timestamp: new Date().toISOString() };
    useChatStore.setState({
      conversations: [
        { id: 'c1', title: 'Test Chat', mode: 'manual', messages: [userMsg], createdAt: '2026-01-01T00:00:00Z' },
      ],
      activeConversationId: 'c1',
    });

    (listConversations as Mock).mockResolvedValue([
      { id: 'c1', title: 'Test Chat', mode: 'manual', thread_id: 't1', created_at: '2026-01-01T00:00:00Z' },
    ]);

    await useChatStore.getState().hydrate();

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv).toBeDefined();
    expect(conv!.messages).toHaveLength(1);
    expect(conv!.messages[0].content).toBe('Hello world');
  });

  it('does not clobber messages added during an active run', async () => {
    const userMsg = { id: 'u1', role: 'user', content: 'Running query', timestamp: new Date().toISOString() };
    useChatStore.setState({
      conversations: [
        { id: 'c1', title: 'Active Run', mode: 'manual', messages: [userMsg], createdAt: '2026-01-01T00:00:00Z' },
      ],
      activeConversationId: 'c1',
      running: true,
      runStartedAt: Date.now(),
    });

    (listConversations as Mock).mockResolvedValue([
      { id: 'c1', title: 'Active Run', mode: 'manual', created_at: '2026-01-01T00:00:00Z' },
    ]);

    await useChatStore.getState().hydrate();

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv!.messages).toHaveLength(1);
    expect(conv!.messages[0].content).toBe('Running query');
  });

  it('retains locally-created conversations not yet returned by API', async () => {
    useChatStore.setState({
      conversations: [
        { id: 'local-new', title: 'New Chat', mode: 'auto', messages: [
          { id: 'm1', role: 'user', content: 'Brand new', timestamp: new Date().toISOString() },
        ], createdAt: new Date().toISOString() },
      ],
      activeConversationId: 'local-new',
    });

    (listConversations as Mock).mockResolvedValue([
      { id: 'c-old', title: 'Old Chat', mode: 'manual', created_at: '2026-01-01T00:00:00Z' },
    ]);

    await useChatStore.getState().hydrate();

    const state = useChatStore.getState();
    expect(state.conversations).toHaveLength(2);
    const localConv = state.conversations.find((c) => c.id === 'local-new');
    expect(localConv).toBeDefined();
    expect(localConv!.messages).toHaveLength(1);
  });

  it('preserves threadId from in-memory conversation over API', async () => {
    useChatStore.setState({
      conversations: [
        { id: 'c1', title: 'Chat', mode: 'manual', threadId: 'thread-live', messages: [], createdAt: '2026-01-01T00:00:00Z' },
      ],
    });

    (listConversations as Mock).mockResolvedValue([
      { id: 'c1', title: 'Chat', mode: 'manual', thread_id: null, created_at: '2026-01-01T00:00:00Z' },
    ]);

    await useChatStore.getState().hydrate();

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv!.threadId).toBe('thread-live');
  });

  it('starts with empty messages for newly-fetched conversations', async () => {
    (listConversations as Mock).mockResolvedValue([
      { id: 'c-new', title: 'Fresh', mode: 'auto', created_at: '2026-04-01T00:00:00Z' },
    ]);

    await useChatStore.getState().hydrate();

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c-new');
    expect(conv).toBeDefined();
    expect(conv!.messages).toHaveLength(0);
  });
});
