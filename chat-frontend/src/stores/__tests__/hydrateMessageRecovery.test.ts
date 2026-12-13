import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

const ACTIVE_RUN_STORAGE_KEY = 'chat-active-run';

vi.mock('../../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([
    { id: 'c1', title: 'Test', mode: 'manual', workflow_id: null, thread_id: 'th-1', created_at: '2026-01-01T00:00:00Z' },
  ]),
  createConversation: vi.fn(),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({
    messages: [
      {
        id: 'msg-db-1', chat_id: 'c1', query: 'Run analysis', response: '',
        order_number: 1, workflow_name: null, message_type: 'pending',
        created_at: '2026-01-01T00:00:00Z',
      },
    ],
    has_more: false,
  }),
  saveMessage: vi.fn().mockResolvedValue({}),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../../api/runs', () => ({
  startRun: vi.fn(),
  resumeRun: vi.fn(),
  getRunStatus: vi.fn(),
  terminateRun: vi.fn(),
  subscribeRunEvents: vi.fn().mockReturnValue(new AbortController()),
}));

vi.mock('../../api/chat', () => ({
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../../api/observability', () => ({
  fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({ avg_duration_ms: 0, sample_count: 0 }),
}));

vi.mock('../../api/evaluations', () => ({
  pollEvaluation: vi.fn().mockResolvedValue(null),
}));

import { useChatStore } from '../chatStore';
import { dropRuns } from '../runTurn';
import { getRunStatus, subscribeRunEvents } from '../../api/runs';
import { updateMessage, saveMessage } from '../../api/history';

describe('hydrate message recovery', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    dropRuns();
    localStorage.clear();
    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      running: false,
      runStartedAt: null,
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
      completionData: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
    });
  });

  it('restores the user message from DB and shows it without empty response', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({
        conversationId: 'c1',
        runId: 'r1',
        startedAt: Date.now() - 5000,
        message: 'Run analysis',
        messageRecordId: 'msg-db-1',
      }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv?.messages).toHaveLength(1);
    expect(conv?.messages[0].role).toBe('user');
    expect(conv?.messages[0].content).toBe('Run analysis');
  });

  it('calls updateMessage (not saveMessage) when done fires with messageRecordId', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({
        conversationId: 'c1',
        runId: 'r1',
        startedAt: Date.now() - 5000,
        message: 'Run analysis',
        messageRecordId: 'msg-db-1',
      }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    onEvent({ type: 'done', response: 'Analysis complete', workflow_name: 'Analyzer' });

    expect(updateMessage).toHaveBeenCalledWith('c1', 'msg-db-1', expect.objectContaining({
      response: 'Analysis complete',
      workflow_name: 'Analyzer',
      message_type: 'exchange',
    }));

    expect(saveMessage).not.toHaveBeenCalledWith('c1', expect.objectContaining({
      query: expect.any(String),
      response: 'Analysis complete',
    }));
  });

  it('falls back to saveMessage when messageRecordId is missing', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({
        conversationId: 'c1',
        runId: 'r1',
        startedAt: Date.now() - 5000,
        message: 'Run analysis',
      }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    onEvent({ type: 'done', response: 'Analysis complete' });

    expect(updateMessage).not.toHaveBeenCalled();
    expect(saveMessage).toHaveBeenCalledWith('c1', expect.objectContaining({
      query: 'Run analysis',
      response: 'Analysis complete',
    }));
  });

  it('calls updateMessage on interrupt events during hydrate', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({
        conversationId: 'c1',
        runId: 'r1',
        startedAt: Date.now(),
        message: 'Run analysis',
        messageRecordId: 'msg-db-1',
      }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    onEvent({
      type: 'interrupt',
      interrupt_prompt: 'Approve?',
      interrupt_node: 'approval_node',
    });

    expect(updateMessage).toHaveBeenCalledWith('c1', 'msg-db-1', expect.objectContaining({
      response: 'Approve?',
      message_type: 'clarifier',
    }));
  });
});
