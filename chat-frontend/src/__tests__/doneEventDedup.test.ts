import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

vi.mock('../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn(),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  saveMessage: vi.fn().mockResolvedValue({ id: 'rec-1' }),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn().mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1' }),
  resumeRun: vi.fn(),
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
import { dropRuns } from '../stores/runTurn';
import { subscribeRunEvents, getRunStatus } from '../api/runs';
import { listConversations } from '../api/history';
import type { SSEEvent } from '../types/execution';

function resetStore() {
  useChatStore.setState({
    conversations: [],
    activeConversationId: null,
    running: false,
    runStartedAt: null,
    streamingContent: '',
    activeNodeName: null,
    activeThinking: [],
    activeToolCalls: [],
    activeTrajectory: [],
    activeRoutingSteps: [],
    activeDocumentProgress: null,
    expectedDuration: null,
    completionData: null,
    pendingRouteMatch: null,
    evaluations: {},
  });
}

describe('done-event deduplication', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    dropRuns();
    localStorage.clear();
    resetStore();
  });

  it('prevents duplicate assistant messages when hydrate done fires twice', async () => {
    const runId = `run-hydrate-${Date.now()}`;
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

    let capturedOnEvent: ((event: SSEEvent) => void) | null = null;
    (subscribeRunEvents as Mock).mockImplementation(
      (_runId: string, onEvent: (event: SSEEvent) => void) => {
        capturedOnEvent = onEvent;
        return new AbortController();
      },
    );

    await useChatStore.getState().hydrate();

    expect(capturedOnEvent).not.toBeNull();

    const doneEvent: SSEEvent = {
      type: 'done',
      response: 'Final answer',
      workflow_name: 'test-wf',
    };

    capturedOnEvent!(doneEvent);
    capturedOnEvent!(doneEvent);

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    const assistantMsgs = conv!.messages.filter((m) => m.role === 'assistant');
    expect(assistantMsgs).toHaveLength(1);
    expect(assistantMsgs[0].content).toBe('Final answer');
  });

  it('does not follow a run a second time when another page hydrates', async () => {
    const runId = `run-abort-${Date.now()}`;
    localStorage.setItem(
      'chat-active-run',
      JSON.stringify({ conversationId: 'c1', runId, startedAt: Date.now() }),
    );

    useChatStore.setState({
      conversations: [
        { id: 'c1', title: 'Chat', mode: 'manual' as const, messages: [], createdAt: '2026-01-01T00:00:00Z' },
      ],
      activeConversationId: 'c1',
    });

    (listConversations as Mock).mockResolvedValue([
      { id: 'c1', title: 'Chat', mode: 'manual', created_at: '2026-01-01T00:00:00Z' },
    ]);
    (getRunStatus as Mock).mockResolvedValue({ status: 'running', last_event_id: null });
    const stream = new AbortController();
    (subscribeRunEvents as Mock).mockReturnValue(stream);

    await useChatStore.getState().hydrate();
    await useChatStore.getState().hydrate();

    expect(subscribeRunEvents).toHaveBeenCalledTimes(1);
    expect(stream.signal.aborted).toBe(false);
  });
});
