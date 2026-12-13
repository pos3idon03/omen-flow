import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

const ACTIVE_RUN_STORAGE_KEY = 'chat-active-run';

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
import { dropRuns } from '../stores/runTurn';
import { getRunStatus, subscribeRunEvents } from '../api/runs';
import { updateMessage } from '../api/history';
import { fetchWorkflowAvgDuration } from '../api/observability';

describe('hydrate reconnection', () => {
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

  it('restores runStartedAt from persisted data instead of using Date.now()', async () => {
    const originalStartedAt = Date.now() - 60_000;
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: originalStartedAt, workflowId: 'w1' }),
    );

    (getRunStatus as Mock).mockResolvedValue({
      run_id: 'r1',
      status: 'running',
      last_event_id: '100-0',
    });

    await useChatStore.getState().hydrate();

    const state = useChatStore.getState();
    expect(state.running).toBe(true);
    expect(state.runStartedAt).toBe(originalStartedAt);
  });

  it('falls back to Date.now() when startedAt is not persisted', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1' }),
    );

    (getRunStatus as Mock).mockResolvedValue({
      run_id: 'r1',
      status: 'running',
      last_event_id: '100-0',
    });

    const before = Date.now();
    await useChatStore.getState().hydrate();
    const after = Date.now();

    const { runStartedAt } = useChatStore.getState();
    expect(runStartedAt).toBeGreaterThanOrEqual(before);
    expect(runStartedAt).toBeLessThanOrEqual(after);
  });

  it('subscribes with a functional onEvent handler (not no-op)', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: Date.now() }),
    );

    (getRunStatus as Mock).mockResolvedValue({
      run_id: 'r1',
      status: 'running',
      last_event_id: '100-0',
    });

    await useChatStore.getState().hydrate();

    expect(subscribeRunEvents).toHaveBeenCalledWith(
      'r1',
      expect.any(Function),
      expect.any(Function),
      expect.any(Function),
      '100-0',
    );

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    expect(onEvent).not.toBe(expect.any(Function));
    expect(typeof onEvent).toBe('function');

    onEvent({ type: 'thinking', content: 'Pondering...' });
    expect(useChatStore.getState().activeThinking).toContain('Pondering...');
  });

  it('processes chunk events to build trajectory on reconnect', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: Date.now() }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    onEvent({ type: 'chunk', node: 'researcher' });
    onEvent({ type: 'chunk', node: 'writer' });

    const traj = useChatStore.getState().activeTrajectory;
    expect(traj).toHaveLength(2);
    expect(traj[0].node).toBe('researcher');
    expect(traj[0].status).toBe('completed');
    expect(traj[1].node).toBe('writer');
    expect(traj[1].status).toBe('active');
  });

  it('processes done event to add assistant message on reconnect', async () => {
    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'Test', mode: 'manual', messages: [
        { id: 'u1', role: 'user', content: 'Hello', timestamp: new Date().toISOString() },
      ], createdAt: new Date().toISOString() }],
    });
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: Date.now() - 5000 }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    onEvent({ type: 'done', response: 'Here is the result' });

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    const assistantMsgs = conv?.messages.filter((m) => m.role === 'assistant');
    expect(assistantMsgs).toHaveLength(1);
    expect(assistantMsgs![0].content).toBe('Here is the result');

    expect(useChatStore.getState().completionData).not.toBeNull();
    expect(useChatStore.getState().completionData!.actualDuration).toBeGreaterThan(0);
  });

  it('re-fetches expectedDuration when workflowId is persisted', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: Date.now(), workflowId: 'wf-42' }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });
    (fetchWorkflowAvgDuration as Mock).mockResolvedValue({ avg_duration_ms: 300_000, sample_count: 5 });

    await useChatStore.getState().hydrate();
    await vi.waitFor(() => {
      expect(fetchWorkflowAvgDuration).toHaveBeenCalledWith('wf-42');
    });
  });

  it('clears persisted run when status is not running or queued', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: Date.now() }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'done', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    expect(localStorage.getItem(ACTIVE_RUN_STORAGE_KEY)).toBeNull();
    expect(useChatStore.getState().running).toBe(false);
  });

  it('handles error event on reconnect by showing error message', async () => {
    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'Test', mode: 'manual', messages: [], createdAt: new Date().toISOString() }],
    });
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({ conversationId: 'c1', runId: 'r1', startedAt: Date.now() }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onError = (subscribeRunEvents as Mock).mock.calls[0][2];
    onError(new Error('Connection lost'));

    const state = useChatStore.getState();
    expect(state.running).toBe(false);
    const conv = state.conversations.find((c) => c.id === 'c1');
    const errorMsgs = conv?.messages.filter((m) => m.role === 'system' && m.content.includes('Connection lost'));
    expect(errorMsgs).toHaveLength(1);
  });

  it('calls updateMessage on done when messageRecordId is persisted', async () => {
    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'Test', mode: 'manual', messages: [
        { id: 'u1', role: 'user', content: 'Hello', timestamp: new Date().toISOString() },
      ], createdAt: new Date().toISOString() }],
    });
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({
        conversationId: 'c1',
        runId: 'r1',
        startedAt: Date.now() - 5000,
        message: 'Hello',
        messageRecordId: 'msg-db-1',
      }),
    );
    (getRunStatus as Mock).mockResolvedValue({ run_id: 'r1', status: 'running', last_event_id: '100-0' });

    await useChatStore.getState().hydrate();

    const onEvent = (subscribeRunEvents as Mock).mock.calls[0][1];
    onEvent({ type: 'done', response: 'Done result', workflow_name: 'Agent' });

    expect(updateMessage).toHaveBeenCalledWith('c1', 'msg-db-1', expect.objectContaining({
      response: 'Done result',
      workflow_name: 'Agent',
      message_type: 'exchange',
    }));
  });

  it('updates pending message when run already completed on hydrate', async () => {
    localStorage.setItem(
      ACTIVE_RUN_STORAGE_KEY,
      JSON.stringify({
        conversationId: 'c1',
        runId: 'r1',
        startedAt: Date.now(),
        messageRecordId: 'msg-db-2',
        message: 'my query',
      }),
    );
    (getRunStatus as Mock).mockResolvedValue({
      run_id: 'r1',
      status: 'done',
      last_event_id: '200-0',
      last_event: { type: 'done', response: 'Final answer', workflow_name: 'W1' },
    });

    await useChatStore.getState().hydrate();

    expect(updateMessage).toHaveBeenCalledWith('c1', 'msg-db-2', expect.objectContaining({
      response: 'Final answer',
      message_type: 'exchange',
      workflow_name: 'W1',
    }));
    expect(localStorage.getItem(ACTIVE_RUN_STORAGE_KEY)).toBeNull();
  });
});
