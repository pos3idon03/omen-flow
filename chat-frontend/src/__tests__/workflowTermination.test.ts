import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

vi.mock('../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn().mockResolvedValue({ id: 'c1', title: 'New Chat', mode: 'manual', created_at: '2026-01-01T00:00:00Z' }),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  saveMessage: vi.fn().mockResolvedValue({ id: 'rec-1' }),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn().mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1' }),
  resumeRun: vi.fn().mockResolvedValue({ run_id: 'run-2', thread_id: 'thread-1' }),
  getRunStatus: vi.fn().mockResolvedValue({ status: 'running' }),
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
import { subscribeRunEvents, getRunStatus } from '../api/runs';
import { listConversations, saveMessage, updateMessage } from '../api/history';
import type { SSEEvent } from '../types/execution';

function resetStore() {
  useChatStore.setState({
    conversations: [],
    activeConversationId: null,
    running: false,
    runStartedAt: null,
    controller: null,
    streamingContent: '',
    activeNodeName: null,
    activeThinking: [],
    activeToolCalls: [],
    activeTrajectory: [],
    activeRoutingSteps: [],
    activeDocumentProgress: null,
    expectedDuration: null,
    completionData: null,
    interruptPending: false,
    pendingRouteMatch: null,
    evaluations: {},
  });
}

describe('workflow error/terminated event handling', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    resetStore();
  });

  describe('_executeWorkflow', () => {
    it('shows system message on error event', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
        selectedWorkflowId: null,
        selectedJobPositionId: null,
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', 'Test Workflow');

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      capturedOnEvent!({ type: 'error', message: 'CancelledError()' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('terminated due to an error');
      expect(systemMsgs[0].content).toContain('CancelledError()');
    });

    it('shows system message on terminated event', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', 'Test Workflow');

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      capturedOnEvent!({ type: 'terminated', thread_id: 'thread-1' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('terminated before it could complete');
    });

    it('shows fallback message when stream ends without terminal event', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      let capturedOnDone: (() => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void, _onError: unknown, onDone: () => void) => {
          capturedOnEvent = onEvent;
          capturedOnDone = onDone;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', 'Test Workflow');

      await vi.waitFor(() => expect(capturedOnDone).not.toBeNull());

      capturedOnEvent!({ type: 'chunk', node: 'supervisor' } as SSEEvent);
      capturedOnDone!();

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('completed without producing a response');
    });

    it('does not show fallback when done event was received', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      let capturedOnDone: (() => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void, _onError: unknown, onDone: () => void) => {
          capturedOnEvent = onEvent;
          capturedOnDone = onDone;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', 'Test Workflow');

      await vi.waitFor(() => expect(capturedOnDone).not.toBeNull());

      capturedOnEvent!({ type: 'done', response: 'Here are the results' } as SSEEvent);
      capturedOnDone!();

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(0);
      const assistantMsgs = conv!.messages.filter((m) => m.role === 'assistant');
      expect(assistantMsgs).toHaveLength(1);
      expect(assistantMsgs[0].content).toBe('Here are the results');
    });

    it('persists error event to message history via updateMessage', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      (saveMessage as Mock).mockResolvedValue({ id: 'rec-pending' });

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', 'Test Workflow');

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      await vi.waitFor(() => {
        const pending = (saveMessage as Mock).mock.calls.find(
          (call: unknown[]) => (call[1] as { message_type?: string }).message_type === 'pending',
        );
        return expect(pending).toBeDefined();
      });

      capturedOnEvent!({ type: 'error', message: 'timeout' } as SSEEvent);

      await vi.waitFor(() => {
        const calls = (updateMessage as Mock).mock.calls;
        return expect(calls.length).toBeGreaterThanOrEqual(1);
      });

      const updateCalls = (updateMessage as Mock).mock.calls;
      const errorCall = updateCalls.find(
        (call: unknown[]) => (call[2] as { message_type?: string }).message_type === 'error',
      );
      expect(errorCall).toBeDefined();
      expect((errorCall![2] as { metadata?: { error?: string } }).metadata?.error).toBe('timeout');
    });
  });

  describe('hydration', () => {
    it('shows error message when hydrated run sends error event', async () => {
      const runId = `run-error-${Date.now()}`;
      localStorage.setItem(
        'chat-active-run',
        JSON.stringify({ conversationId: 'c1', runId, startedAt: Date.now(), message: 'Hello' }),
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'Hello', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      (listConversations as Mock).mockResolvedValue([
        { id: 'c1', title: 'Chat', mode: 'manual', created_at: '2026-01-01T00:00:00Z' },
      ]);
      (getRunStatus as Mock).mockResolvedValue({ status: 'running', last_event_id: null });

      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      await useChatStore.getState().hydrate();

      expect(capturedOnEvent).not.toBeNull();

      capturedOnEvent!({ type: 'error', message: 'CancelledError()' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('terminated due to an error');
    });

    it('shows fallback when hydrated run stream ends silently', async () => {
      const runId = `run-silent-${Date.now()}`;
      localStorage.setItem(
        'chat-active-run',
        JSON.stringify({ conversationId: 'c1', runId, startedAt: Date.now(), message: 'Hello' }),
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'Hello', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      (listConversations as Mock).mockResolvedValue([
        { id: 'c1', title: 'Chat', mode: 'manual', created_at: '2026-01-01T00:00:00Z' },
      ]);
      (getRunStatus as Mock).mockResolvedValue({ status: 'running', last_event_id: null });

      let capturedOnDone: (() => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, _onEvent: unknown, _onError: unknown, onDone: () => void) => {
          capturedOnDone = onDone;
          return new AbortController();
        },
      );

      await useChatStore.getState().hydrate();

      expect(capturedOnDone).not.toBeNull();

      capturedOnDone!();

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('completed without producing a response');
    });
  });

  describe('resumeInterrupt', () => {
    it('shows system message on error event during resume', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (subscribeRunEvents as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [
              { id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() },
              { id: 'i1', role: 'interrupt', content: 'Need input', timestamp: new Date().toISOString() },
            ],
            createdAt: '2026-01-01T00:00:00Z',
            threadId: 'thread-1',
            interruptWorkflowId: 'wf-1',
          },
        ],
        activeConversationId: 'c1',
        interruptPending: true,
      });

      await useChatStore.getState().resumeInterrupt('yes, proceed');

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      capturedOnEvent!({ type: 'error', message: 'Graph execution failed' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('terminated due to an error');
      expect(systemMsgs[0].content).toContain('Graph execution failed');
    });
  });
});
