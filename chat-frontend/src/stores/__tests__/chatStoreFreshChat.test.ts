import { describe, it, expect, beforeEach, vi } from 'vitest';

vi.mock('../../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn().mockResolvedValue({
    id: 'c1', title: 'New Chat', mode: 'auto',
    workflow_id: null, thread_id: null, created_at: new Date().toISOString(),
  }),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  saveMessage: vi.fn().mockResolvedValue({
    id: 'msg-db-1', chat_id: 'c1', query: '', response: '',
    order_number: 1, message_type: 'pending', created_at: new Date().toISOString(),
  }),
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
import { matchWorkflowRoute } from '../../api/chat';

function seedConversation() {
  useChatStore.setState({
    conversations: [{
      id: 'c1', title: 'Chat', mode: 'auto',
      messages: [
        { id: 'msg-1', role: 'user', content: 'hello', timestamp: new Date().toISOString() },
        { id: 'msg-2', role: 'assistant', content: 'hi there', timestamp: new Date().toISOString() },
      ],
      createdAt: new Date().toISOString(),
    }],
    activeConversationId: 'c1',
    mode: 'auto',
    selectedWorkflowId: null,
    selectedJobPositionId: 'jp-1',
    running: false,
    runStartedAt: null,
    controller: null,
    streamingContent: '',
    activeThinking: [],
    activeToolCalls: [],
    activeTrajectory: [],
    activeRoutingSteps: [],
    activeDocumentProgress: null,
    completionData: null,
    interruptPending: false,
    pendingRouteMatch: null,
    evaluations: {},
    expectedDuration: null,
    runningConversationIds: new Set(),
  });
}

describe('startFreshChat', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('clears activeConversationId and UI state', () => {
    seedConversation();
    useChatStore.setState({
      streamingContent: 'partial',
      activeNodeName: 'agent',
      activeThinking: ['thought'],
      activeToolCalls: ['tool1'],
      activeTrajectory: [{ node: 'n1', status: 'active', tools: [] }],
      activeRoutingSteps: [{ step: 'analyzing', detail: 'test', stepNumber: 1, totalSteps: 3, status: 'active' }],
      expectedDuration: 5000,
      completionData: { actualDuration: 1000, stepsCount: 1, expectedDuration: 5000 },
      interruptPending: true,
    });

    useChatStore.getState().startFreshChat();

    const s = useChatStore.getState();
    expect(s.activeConversationId).toBeNull();
    expect(s.streamingContent).toBe('');
    expect(s.activeNodeName).toBeNull();
    expect(s.activeThinking).toEqual([]);
    expect(s.activeToolCalls).toEqual([]);
    expect(s.activeTrajectory).toEqual([]);
    expect(s.activeRoutingSteps).toEqual([]);
    expect(s.activeDocumentProgress).toBeNull();
    expect(s.expectedDuration).toBeNull();
    expect(s.completionData).toBeNull();
    expect(s.interruptPending).toBe(false);
    expect(s.pendingRouteMatch).toBeNull();
  });

  it('preserves runningConversationIds so sidebar keeps showing running threads', () => {
    seedConversation();
    useChatStore.setState({ runningConversationIds: new Set(['c1', 'c2']) });

    useChatStore.getState().startFreshChat();

    const ids = useChatStore.getState().runningConversationIds;
    expect(ids.has('c1')).toBe(true);
    expect(ids.has('c2')).toBe(true);
  });

  it('preserves the SSE controller (does not abort background runs) but clears running UI state', () => {
    seedConversation();
    const ctrl = new AbortController();
    useChatStore.setState({
      controller: ctrl,
      running: true,
      runStartedAt: Date.now(),
      runningConversationId: 'c1',
    });

    useChatStore.getState().startFreshChat();

    expect(useChatStore.getState().controller).toBe(ctrl);
    expect(ctrl.signal.aborted).toBe(false);
    expect(useChatStore.getState().running).toBe(false);
    expect(useChatStore.getState().runStartedAt).toBeNull();
    expect(useChatStore.getState().runningConversationId).toBeNull();
  });

  it('clears running UI state so new position shows welcome screen', () => {
    seedConversation();
    useChatStore.setState({
      running: true,
      runStartedAt: Date.now(),
      runningConversationId: 'c1',
      runningConversationIds: new Set(['c1']),
    });

    useChatStore.getState().startFreshChat();

    const s = useChatStore.getState();
    expect(s.activeConversationId).toBeNull();
    expect(s.running).toBe(false);
    expect(s.runStartedAt).toBeNull();
    expect(s.runningConversationId).toBeNull();
    expect(s.runningConversationIds.has('c1')).toBe(true);
  });

  it('preserves conversations array', () => {
    seedConversation();

    useChatStore.getState().startFreshChat();

    expect(useChatStore.getState().conversations).toHaveLength(1);
    expect(useChatStore.getState().conversations[0].id).toBe('c1');
  });

  it('clears pendingRouteMatch from localStorage', () => {
    seedConversation();
    localStorage.setItem('chat-pending-route-match', JSON.stringify({ userMessage: 'test' }));

    useChatStore.getState().startFreshChat();

    expect(localStorage.getItem('chat-pending-route-match')).toBeNull();
  });
});

describe('setSelectedJobPositionId idempotency', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('clears selectedWorkflowId when position changes', () => {
    useChatStore.setState({
      selectedJobPositionId: 'jp-1',
      selectedWorkflowId: 'wf-1',
    });

    useChatStore.getState().setSelectedJobPositionId('jp-2');

    expect(useChatStore.getState().selectedJobPositionId).toBe('jp-2');
    expect(useChatStore.getState().selectedWorkflowId).toBeNull();
  });

  it('does not clear selectedWorkflowId when same position is set', () => {
    useChatStore.setState({
      selectedJobPositionId: 'jp-1',
      selectedWorkflowId: 'wf-1',
    });

    useChatStore.getState().setSelectedJobPositionId('jp-1');

    expect(useChatStore.getState().selectedJobPositionId).toBe('jp-1');
    expect(useChatStore.getState().selectedWorkflowId).toBe('wf-1');
  });

  it('clears selectedWorkflowId when going from a position to null', () => {
    useChatStore.setState({
      selectedJobPositionId: 'jp-1',
      selectedWorkflowId: 'wf-1',
    });

    useChatStore.getState().setSelectedJobPositionId(null);

    expect(useChatStore.getState().selectedJobPositionId).toBeNull();
    expect(useChatStore.getState().selectedWorkflowId).toBeNull();
  });
});

describe('sendMessage skips routing when workflow is explicitly selected on a position', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('calls startRun directly (via _executeWorkflow) when selectedWorkflowId and selectedJobPositionId are set', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'manual',
        messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'manual',
      selectedWorkflowId: 'wf-1',
      selectedJobPositionId: 'jp-1',
      running: false,
      runStartedAt: null,
      controller: null,
      streamingContent: '',
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      completionData: null,
      interruptPending: false,
      pendingRouteMatch: null,
      evaluations: {},
      expectedDuration: null,
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Process invoices');

    expect(matchWorkflowRoute).not.toHaveBeenCalled();
    expect(startRun).toHaveBeenCalledWith('wf-1', 'Process invoices', undefined, undefined);
  });

  it('skips routing even when mode is auto but workflow is selected', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'auto',
        messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'auto',
      selectedWorkflowId: 'wf-1',
      selectedJobPositionId: 'jp-1',
      running: false,
      runStartedAt: null,
      controller: null,
      streamingContent: '',
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      completionData: null,
      interruptPending: false,
      pendingRouteMatch: null,
      evaluations: {},
      expectedDuration: null,
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Process invoices');

    expect(matchWorkflowRoute).not.toHaveBeenCalled();
    expect(startRun).toHaveBeenCalledWith('wf-1', 'Process invoices', undefined, undefined);
  });

  it('falls through to auto-routing when no workflow is selected', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'auto',
        messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'auto',
      selectedWorkflowId: null,
      selectedJobPositionId: 'jp-1',
      running: false,
      runStartedAt: null,
      controller: null,
      streamingContent: '',
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      completionData: null,
      interruptPending: false,
      pendingRouteMatch: null,
      evaluations: {},
      expectedDuration: null,
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Find EU tenders');

    expect(matchWorkflowRoute).toHaveBeenCalled();
  });

  it('uses workflow/position captured before createConversation even if state is cleared during await', async () => {
    const { createConversation } = await import('../../api/history');
    (createConversation as ReturnType<typeof vi.fn>).mockImplementation(async () => {
      useChatStore.setState({
        selectedWorkflowId: null,
        selectedJobPositionId: null,
        mode: 'auto',
      });
      return {
        id: 'c-new', title: 'New Chat', mode: 'manual',
        workflow_id: 'wf-1', thread_id: null, created_at: new Date().toISOString(),
      };
    });

    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      mode: 'manual',
      selectedWorkflowId: 'wf-1',
      selectedJobPositionId: 'jp-1',
      running: false,
      runStartedAt: null,
      controller: null,
      streamingContent: '',
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      completionData: null,
      interruptPending: false,
      pendingRouteMatch: null,
      evaluations: {},
      expectedDuration: null,
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Process invoices');

    expect(matchWorkflowRoute).not.toHaveBeenCalled();
    expect(startRun).toHaveBeenCalledWith('wf-1', 'Process invoices', undefined, undefined);
  });

  it('auto-route passes captured jobPositionId even if cleared during createConversation', async () => {
    const { createConversation } = await import('../../api/history');
    (createConversation as ReturnType<typeof vi.fn>).mockImplementation(async () => {
      useChatStore.setState({
        selectedWorkflowId: null,
        selectedJobPositionId: null,
        mode: 'auto',
      });
      return {
        id: 'c-new', title: 'New Chat', mode: 'auto',
        workflow_id: null, thread_id: null, created_at: new Date().toISOString(),
      };
    });

    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      mode: 'auto',
      selectedWorkflowId: null,
      selectedJobPositionId: 'jp-1',
      running: false,
      runStartedAt: null,
      controller: null,
      streamingContent: '',
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      completionData: null,
      interruptPending: false,
      pendingRouteMatch: null,
      evaluations: {},
      expectedDuration: null,
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Find EU tenders');

    expect(matchWorkflowRoute).toHaveBeenCalledWith(
      'Find EU tenders',
      undefined,
      expect.objectContaining({ jobPositionId: 'jp-1' }),
    );
  });
});
