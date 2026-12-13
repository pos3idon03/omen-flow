import { describe, it, expect, beforeEach, vi } from 'vitest';

const PENDING_ROUTE_MATCH_KEY = 'chat-pending-route-match';

vi.mock('../../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn().mockResolvedValue({
    id: 'c1', title: 'New Chat', mode: 'auto',
    workflow_id: null, thread_id: null, created_at: new Date().toISOString(),
  }),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  saveMessage: vi.fn().mockResolvedValue({ id: 'msg-db-1', chat_id: 'c1', query: '', response: '', order_number: 1, message_type: 'pending', created_at: new Date().toISOString() }),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../../api/runs', () => ({
  startRun: vi.fn().mockResolvedValue({ run_id: 'run-1', thread_id: 'th-1', status: 'queued' }),
  resumeRun: vi.fn(),
  getRunStatus: vi.fn(),
  terminateRun: vi.fn(),
  subscribeRunEvents: vi.fn().mockReturnValue(new AbortController()),
}));

vi.mock('../../api/chat', () => ({
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn().mockResolvedValue({
    matched_workflow: { id: 'wf-1', name: 'Test Workflow', description: 'A test workflow' },
    alternatives: [{ id: 'wf-2', name: 'Alt Workflow', description: 'Alternative' }],
    available_workflows: [],
  }),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../../api/observability', () => ({
  fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({ avg_duration_ms: 0, sample_count: 0 }),
}));

vi.mock('../../api/evaluations', () => ({
  pollEvaluation: vi.fn().mockResolvedValue(null),
}));

import { useChatStore } from '../chatStore';
import { startRun } from '../../api/runs';
import * as historyApi from '../../api/history';

function seedAutoConversation() {
  useChatStore.setState({
    conversations: [{
      id: 'c1', title: 'Chat', mode: 'auto',
      messages: [], createdAt: new Date().toISOString(),
    }],
    activeConversationId: 'c1',
    mode: 'auto',
    selectedWorkflowId: null,
    running: false,
    runStartedAt: null,
    streamingContent: '',
    activeThinking: [],
    activeToolCalls: [],
    activeTrajectory: [],
    activeRoutingSteps: [],
    activeDocumentProgress: null,
    completionData: null,
    pendingRouteMatch: null,
    evaluations: {},
    expectedDuration: null,
  });
}

describe('pendingRouteMatch persistence', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('persists pendingRouteMatch to localStorage on auto-mode route match', async () => {
    seedAutoConversation();

    await useChatStore.getState().sendMessage('Is google live?');

    const raw = localStorage.getItem(PENDING_ROUTE_MATCH_KEY);
    expect(raw).toBeTruthy();
    const persisted = JSON.parse(raw!);
    expect(persisted.userMessage).toBe('Is google live?');
    expect(persisted.matchedWorkflow).toEqual({
      id: 'wf-1', name: 'Test Workflow', description: 'A test workflow',
    });
    expect(persisted.alternatives).toHaveLength(1);
    expect(persisted.rejected).toBe(false);
  });

  it('does not persist File objects (non-serializable) in localStorage', async () => {
    seedAutoConversation();

    await useChatStore.getState().sendMessage('Check this file', [
      new File(['content'], 'doc.pdf', { type: 'application/pdf' }),
    ], { documentContext: 'A PDF document' });

    const raw = localStorage.getItem(PENDING_ROUTE_MATCH_KEY);
    expect(raw).toBeTruthy();
    const persisted = JSON.parse(raw!);
    expect(persisted.files).toBeUndefined();
    expect(persisted.userMessage).toBeTruthy();
  });

  it('clears persisted pendingRouteMatch on confirmWorkflow', async () => {
    seedAutoConversation();
    await useChatStore.getState().sendMessage('Is google live?');
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeTruthy();

    await useChatStore.getState().confirmWorkflow();

    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeNull();
  });

  it('clears persisted pendingRouteMatch on cancelRouteMatch', async () => {
    seedAutoConversation();
    await useChatStore.getState().sendMessage('Is google live?');
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeTruthy();

    useChatStore.getState().cancelRouteMatch();

    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeNull();
  });

  it('clears persisted pendingRouteMatch on selectAlternative', async () => {
    seedAutoConversation();
    await useChatStore.getState().sendMessage('Is google live?');
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeTruthy();

    await useChatStore.getState().selectAlternative('wf-2');

    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeNull();
  });

  it('updates localStorage when rejectWorkflow is called', async () => {
    seedAutoConversation();
    await useChatStore.getState().sendMessage('Is google live?');

    useChatStore.getState().rejectWorkflow('wrong workflow');

    const raw = localStorage.getItem(PENDING_ROUTE_MATCH_KEY);
    const persisted = JSON.parse(raw!);
    expect(persisted.rejected).toBe(true);
    expect(persisted.rejectionReason).toBe('wrong workflow');
  });

  it('clears pendingRouteMatch on resetChat', async () => {
    seedAutoConversation();
    await useChatStore.getState().sendMessage('Is google live?');
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeTruthy();

    useChatStore.getState().resetChat();

    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeNull();
  });

  it('clears pendingRouteMatch on clearAll', async () => {
    seedAutoConversation();
    await useChatStore.getState().sendMessage('Is google live?');
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeTruthy();

    useChatStore.getState().clearAll();

    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeNull();
  });

  it('skips pendingRouteMatch and calls _executeWorkflow when job position is active', async () => {
    seedAutoConversation();
    useChatStore.setState({ selectedJobPositionId: 'jp-1' });

    await useChatStore.getState().sendMessage('Find EU tenders');

    expect(useChatStore.getState().pendingRouteMatch).toBeNull();
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeNull();
    expect(startRun).toHaveBeenCalledWith(
      'wf-1',
      'Find EU tenders',
      undefined,
      undefined,
    );
  });

  it('still creates pendingRouteMatch when no job position is active', async () => {
    seedAutoConversation();
    useChatStore.setState({ selectedJobPositionId: null });

    await useChatStore.getState().sendMessage('Is google live?');

    expect(useChatStore.getState().pendingRouteMatch).not.toBeNull();
    expect(localStorage.getItem(PENDING_ROUTE_MATCH_KEY)).toBeTruthy();
    expect(startRun).not.toHaveBeenCalled();
  });
});

describe('pendingRouteMatch hydration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useChatStore.setState({ pendingRouteMatch: null, activeRoutingSteps: [] });
  });

  it('restores pendingRouteMatch from localStorage during hydrate', async () => {
    const savedMatch = {
      conversationId: 'conv-1',
      userMessage: 'Is google live?',
      matchedWorkflow: { id: 'wf-1', name: 'Test Workflow', description: 'A test workflow' },
      alternatives: [{ id: 'wf-2', name: 'Alt Workflow', description: 'Alternative' }],
      rejected: false,
      userMessageId: 'msg-1',
    };
    localStorage.setItem(PENDING_ROUTE_MATCH_KEY, JSON.stringify(savedMatch));

    vi.mocked(historyApi.listConversations).mockResolvedValue([{
      id: 'conv-1', title: 'Chat', mode: 'auto',
      workflow_id: null, thread_id: null, created_at: '2026-01-01T00:00:00Z',
    }]);
    vi.mocked(historyApi.fetchMessages).mockResolvedValue({ messages: [], has_more: false });

    await useChatStore.getState().hydrate();

    const state = useChatStore.getState();
    expect(state.pendingRouteMatch).toBeTruthy();
    expect(state.pendingRouteMatch!.userMessage).toBe('Is google live?');
    expect(state.pendingRouteMatch!.matchedWorkflow?.id).toBe('wf-1');
    expect(state.pendingRouteMatch!.rejected).toBe(false);
  });

  it('restores routing steps alongside pendingRouteMatch during hydrate', async () => {
    const savedMatch = {
      conversationId: 'conv-1',
      userMessage: 'Is google live?',
      matchedWorkflow: { id: 'wf-1', name: 'Test Workflow', description: 'A test workflow' },
      alternatives: [],
      rejected: false,
    };
    localStorage.setItem(PENDING_ROUTE_MATCH_KEY, JSON.stringify(savedMatch));

    vi.mocked(historyApi.listConversations).mockResolvedValue([{
      id: 'conv-1', title: 'Chat', mode: 'auto',
      workflow_id: null, thread_id: null, created_at: '2026-01-01T00:00:00Z',
    }]);
    vi.mocked(historyApi.fetchMessages).mockResolvedValue({ messages: [], has_more: false });

    await useChatStore.getState().hydrate();

    const steps = useChatStore.getState().activeRoutingSteps;
    expect(steps).toHaveLength(3);
    expect(steps[0].status).toBe('completed');
    expect(steps[1].status).toBe('completed');
    expect(steps[2].status).toBe('completed');
    expect(steps[2].detail).toContain('Test Workflow');
  });

  it('restores rejected state from localStorage during hydrate', async () => {
    const savedMatch = {
      conversationId: 'conv-1',
      userMessage: 'Is google live?',
      matchedWorkflow: { id: 'wf-1', name: 'Test Workflow', description: 'A test workflow' },
      alternatives: [],
      rejected: true,
      rejectionReason: 'wrong workflow',
    };
    localStorage.setItem(PENDING_ROUTE_MATCH_KEY, JSON.stringify(savedMatch));

    vi.mocked(historyApi.listConversations).mockResolvedValue([{
      id: 'conv-1', title: 'Chat', mode: 'auto',
      workflow_id: null, thread_id: null, created_at: '2026-01-01T00:00:00Z',
    }]);
    vi.mocked(historyApi.fetchMessages).mockResolvedValue({ messages: [], has_more: false });

    await useChatStore.getState().hydrate();

    const state = useChatStore.getState();
    expect(state.pendingRouteMatch!.rejected).toBe(true);
    expect(state.pendingRouteMatch!.rejectionReason).toBe('wrong workflow');
  });

  it('does not restore pendingRouteMatch when nothing is persisted', async () => {
    vi.mocked(historyApi.listConversations).mockResolvedValue([{
      id: 'conv-1', title: 'Chat', mode: 'auto',
      workflow_id: null, thread_id: null, created_at: '2026-01-01T00:00:00Z',
    }]);
    vi.mocked(historyApi.fetchMessages).mockResolvedValue({ messages: [], has_more: false });

    await useChatStore.getState().hydrate();

    expect(useChatStore.getState().pendingRouteMatch).toBeNull();
  });
});
