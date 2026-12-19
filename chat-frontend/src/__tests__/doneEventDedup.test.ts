import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

vi.mock('../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn(),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn().mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1' }),
  resumeRun: vi.fn(),
  getRunStatus: vi.fn().mockResolvedValue({ status: 'running' }),
  terminateRun: vi.fn(),
  followRun: vi.fn().mockReturnValue(new AbortController()),
}));

vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  startRoute: vi.fn(),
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
import { followRun } from '../api/runs';
import { fetchMessages } from '../api/history';
import type { SSEEvent } from '../types/execution';

function resetStore() {
  useChatStore.setState({
    conversations: [],
    activeConversationId: null,
    running: false,
    runStartedAt: null,
    activeNodeName: null,
    activeTrajectory: [],
    activeRoutingSteps: [],
    activeDocumentProgress: null,
    expectedDuration: null,
    completionData: null,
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

  /** The page is opened on a conversation with a run at work. */
  function runAtWork(runId: string) {
    (fetchMessages as Mock).mockResolvedValue({ has_more: false, messages: [{
      id: 'r1', chat_id: 'c1', query: 'Hello', response: '', order_number: 1, workflow_name: null, message_type: 'pending',
      created_at: '2026-01-01T00:00:00Z', metadata: { run_id: runId, workflow_id: 'wf' },
    }] });
    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'Chat', mode: 'manual' as const, messages: [], createdAt: '2026-01-01T00:00:00Z' }],
    });
  }

  it('prevents duplicate assistant messages when done comes twice', async () => {
    runAtWork(`run-twice-${Date.now()}`);
    let capturedOnEvent: ((event: SSEEvent) => void) | null = null;
    (followRun as Mock).mockImplementation(
      (_runId: string, onEvent: (event: SSEEvent) => void) => {
        capturedOnEvent = onEvent;
        return new AbortController();
      },
    );

    await useChatStore.getState().switchConversation('c1');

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

  it('does not follow a run a second time when its conversation is opened again', async () => {
    runAtWork(`run-abort-${Date.now()}`);
    const stream = new AbortController();
    (followRun as Mock).mockReturnValue(stream);

    await useChatStore.getState().switchConversation('c1');
    await useChatStore.getState().switchConversation('c1');

    expect(followRun).toHaveBeenCalledTimes(1);
    expect(stream.signal.aborted).toBe(false);
  });
});
