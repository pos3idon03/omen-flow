import { describe, it, expect, beforeEach, vi } from 'vitest';

const mockGenerateChatTitle = vi.fn();

vi.mock('../api/history', () => ({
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

vi.mock('../api/runs', () => ({
  startRun: vi.fn().mockResolvedValue({ run_id: 'run-1', thread_id: 'th-1', status: 'queued' }),
  resumeRun: vi.fn(),
  getRunStatus: vi.fn(),
  terminateRun: vi.fn(),
  subscribeRunEvents: vi.fn().mockReturnValue(new AbortController()),
}));

vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(),
  terminateThread: vi.fn(),
  matchWorkflowRoute: vi.fn().mockResolvedValue({
    matched_workflow: { id: 'wf-1', name: 'Test Workflow', description: '' },
    alternatives: [],
    available_workflows: [],
  }),
  generateChatTitle: (...args: unknown[]) => mockGenerateChatTitle(...args),
}));

vi.mock('../api/observability', () => ({
  fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({ avg_duration_ms: 0, sample_count: 0 }),
}));

vi.mock('../api/evaluations', () => ({
  pollEvaluation: vi.fn().mockResolvedValue(null),
}));

import { useChatStore } from '../stores/chatStore';
import { updateConversation } from '../api/history';

function seedNewConversation() {
  useChatStore.setState({
    conversations: [{
      id: 'c1', title: 'New Chat', mode: 'manual',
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
}

describe('generateChatTitle integration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('calls generateChatTitle API with query, jobPositionId and workflowId on sendMessage', async () => {
    mockGenerateChatTitle.mockResolvedValue('Interview Scheduling Request');
    seedNewConversation();

    await useChatStore.getState().sendMessage('Schedule an interview');

    expect(mockGenerateChatTitle).toHaveBeenCalledWith(
      'Schedule an interview',
      'jp-1',
      'wf-1',
    );
  });

  it('updates conversation title with LLM-generated title', async () => {
    mockGenerateChatTitle.mockResolvedValue('Interview Scheduling Request');
    seedNewConversation();

    await useChatStore.getState().sendMessage('Schedule an interview');
    await vi.waitFor(() => {
      expect(mockGenerateChatTitle).toHaveBeenCalled();
    });
    await new Promise((r) => setTimeout(r, 10));

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv?.title).toBe('Interview Scheduling Request');
  });

  it('persists LLM title to backend via updateConversation', async () => {
    mockGenerateChatTitle.mockResolvedValue('Draft Email Summary');
    seedNewConversation();

    await useChatStore.getState().sendMessage('draft an email');
    await vi.waitFor(() => {
      expect(mockGenerateChatTitle).toHaveBeenCalled();
    });
    await new Promise((r) => setTimeout(r, 10));

    expect(updateConversation).toHaveBeenCalledWith('c1', { title: 'Draft Email Summary' });
  });

  it('falls back to truncated text when generateChatTitle fails', async () => {
    mockGenerateChatTitle.mockRejectedValue(new Error('API error'));
    seedNewConversation();

    await useChatStore.getState().sendMessage('Process invoices for Q1');
    await new Promise((r) => setTimeout(r, 10));

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv?.title).toBe('Process invoices for Q1');
  });

  it('does not overwrite title if it was already changed from New Chat', async () => {
    mockGenerateChatTitle.mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve('Late Title'), 50)),
    );
    seedNewConversation();

    useChatStore.setState({
      conversations: useChatStore.getState().conversations.map((c) =>
        c.id === 'c1' ? { ...c, title: 'Already Set' } : c,
      ),
    });

    await useChatStore.getState().sendMessage('something');
    await new Promise((r) => setTimeout(r, 100));

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv?.title).toBe('Already Set');
  });

  it('passes undefined for jobPositionId and workflowId when not set', async () => {
    mockGenerateChatTitle.mockResolvedValue('General Chat');
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'New Chat', mode: 'auto',
        messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'auto',
      selectedWorkflowId: null,
      selectedJobPositionId: null,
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

    await useChatStore.getState().sendMessage('hello world');
    await new Promise((r) => setTimeout(r, 10));

    expect(mockGenerateChatTitle).toHaveBeenCalledWith(
      'hello world',
      undefined,
      undefined,
    );
  });
});

describe('_executeWorkflow title generation', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('calls generateChatTitle when title is New Chat', async () => {
    mockGenerateChatTitle.mockResolvedValue('Process Invoices Now');
    seedNewConversation();

    useChatStore.getState()._executeWorkflow(
      'wf-1',
      'Process invoices for Q1',
      'Invoice Processor',
    );

    await new Promise((r) => setTimeout(r, 10));

    expect(mockGenerateChatTitle).toHaveBeenCalledWith(
      'Process invoices for Q1',
      'jp-1',
      'wf-1',
    );
  });

  it('falls back to workflowName when generateChatTitle fails in _executeWorkflow', async () => {
    mockGenerateChatTitle.mockRejectedValue(new Error('LLM down'));
    seedNewConversation();

    useChatStore.getState()._executeWorkflow(
      'wf-1',
      'Process invoices',
      'Invoice Processor',
    );

    await new Promise((r) => setTimeout(r, 50));

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv?.title).toBe('Invoice Processor');
  });

  it('does not update title if already changed', async () => {
    mockGenerateChatTitle.mockResolvedValue('New Generated Title');
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Already Named', mode: 'manual',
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

    useChatStore.getState()._executeWorkflow(
      'wf-1',
      'Process invoices',
      'Invoice Processor',
    );

    await new Promise((r) => setTimeout(r, 50));

    const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
    expect(conv?.title).toBe('Already Named');
    expect(mockGenerateChatTitle).not.toHaveBeenCalled();
  });
});
