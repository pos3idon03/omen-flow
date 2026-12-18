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
    alternatives: [],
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

vi.mock('../../api/agents', () => ({
  streamAgentChat: vi.fn().mockReturnValue(new AbortController()),
}));

vi.mock('../../api/jobPositions', () => ({
  getJobPosition: vi.fn().mockResolvedValue({
    id: 'jp-1',
    name: 'Test Position',
    agents: [
      { id: 'agent-a', name: 'Agent A' },
      { id: 'agent-b', name: 'Agent B' },
    ],
    workflows: [],
  }),
}));

const mockDeepAgentSendMessage = vi.fn().mockResolvedValue('deep-conv-1');
const mockPlans = { conversationId: null as string | null, clear: vi.fn(), loadConversation: vi.fn() };

vi.mock('../deepAgentStore', () => ({
  useDeepAgentStore: {
    getState: () => ({
      sendMessage: mockDeepAgentSendMessage,
      ...mockPlans,
    }),
    setState: vi.fn(),
  },
}));

import { clearChatNavigate, setChatNavigate, useChatStore } from '../chatStore';
import { streamAgentChat } from '../../api/agents';

describe('positionMode state management', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useChatStore.setState({
      positionMode: 'workflows',
      selectedWorkflowId: null,
      selectedAgentId: null,
      selectedJobPositionId: null,
    });
  });

  it('defaults positionMode to workflows', () => {
    expect(useChatStore.getState().positionMode).toBe('workflows');
  });

  it('setPositionMode updates mode and clears selections', () => {
    useChatStore.setState({ selectedWorkflowId: 'wf-1', selectedAgentId: 'ag-1' });

    useChatStore.getState().setPositionMode('agents');

    const s = useChatStore.getState();
    expect(s.positionMode).toBe('agents');
    expect(s.selectedWorkflowId).toBeNull();
    expect(s.selectedAgentId).toBeNull();
  });

  it('setPositionMode to free_planning clears selections', () => {
    useChatStore.setState({ selectedWorkflowId: 'wf-1', selectedAgentId: 'ag-1' });

    useChatStore.getState().setPositionMode('free_planning');

    const s = useChatStore.getState();
    expect(s.positionMode).toBe('free_planning');
    expect(s.selectedWorkflowId).toBeNull();
    expect(s.selectedAgentId).toBeNull();
  });

  it('setSelectedAgentId updates the agent selection', () => {
    useChatStore.getState().setSelectedAgentId('agent-1');
    expect(useChatStore.getState().selectedAgentId).toBe('agent-1');
  });

  it('setSelectedJobPositionId clears both workflow and agent selections', () => {
    useChatStore.setState({
      selectedJobPositionId: 'jp-1',
      selectedWorkflowId: 'wf-1',
      selectedAgentId: 'ag-1',
    });

    useChatStore.getState().setSelectedJobPositionId('jp-2');

    const s = useChatStore.getState();
    expect(s.selectedJobPositionId).toBe('jp-2');
    expect(s.selectedWorkflowId).toBeNull();
    expect(s.selectedAgentId).toBeNull();
  });

  it('clearAll resets positionMode to workflows and clears agent selection', () => {
    useChatStore.setState({
      positionMode: 'agents',
      selectedAgentId: 'ag-1',
    });

    useChatStore.getState().clearAll();

    const s = useChatStore.getState();
    expect(s.positionMode).toBe('workflows');
    expect(s.selectedAgentId).toBeNull();
  });
});

describe('sendMessage agent mode branching', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('calls streamAgentChat when positionMode is agents and an agent is selected', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'manual',
        messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'manual',
      positionMode: 'agents',
      selectedAgentId: 'agent-1',
      selectedWorkflowId: null,
      selectedJobPositionId: 'jp-1',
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
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Analyze this document');

    await vi.waitFor(() => {
      expect(streamAgentChat).toHaveBeenCalledWith(
        'agent-1',
        'Analyze this document',
        expect.any(Function),
        expect.any(Function),
        expect.any(Function),
        undefined,
        undefined,
      );
    });
  });

  it('still executes agent even when state is cleared during createConversation', async () => {
    const { createConversation } = await import('../../api/history');
    const mockCreate = vi.mocked(createConversation);

    mockCreate.mockImplementation(async () => {
      useChatStore.setState({
        selectedJobPositionId: null,
        selectedAgentId: null,
        selectedWorkflowId: null,
      });
      return {
        id: 'c-new', title: 'New Chat', mode: 'manual',
        workflow_id: null, thread_id: null, created_at: new Date().toISOString(),
      };
    });

    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      mode: 'manual',
      positionMode: 'agents',
      selectedAgentId: 'agent-1',
      selectedWorkflowId: null,
      selectedJobPositionId: 'jp-1',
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
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Hello agent');

    await vi.waitFor(() => {
      expect(streamAgentChat).toHaveBeenCalledWith(
        'agent-1',
        'Hello agent',
        expect.any(Function),
        expect.any(Function),
        expect.any(Function),
        undefined,
        undefined,
      );
    });

    const msgs = useChatStore.getState().conversations
      .flatMap((c) => c.messages)
      .filter((m) => m.content === 'Please select a workflow first.');
    expect(msgs).toHaveLength(0);
  });
});

describe('sendMessage free_planning mode', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('delegates to deepAgentStore.sendMessage with position agent IDs', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'manual',
        messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'manual',
      positionMode: 'free_planning',
      selectedAgentId: null,
      selectedWorkflowId: null,
      selectedJobPositionId: 'jp-1',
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
      runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Plan a research task');

    await vi.waitFor(() => {
      expect(mockDeepAgentSendMessage).toHaveBeenCalledWith(
        'Plan a research task',
        { agentIds: ['agent-a', 'agent-b'], origin: 'free_planning', attachments: undefined },
      );
    });

    const msgs = useChatStore.getState().conversations
      .flatMap((c) => c.messages)
      .filter((m) => m.content === 'Please select a workflow first.');
    expect(msgs).toHaveLength(0);
  });

  it('gives the files of the message to the plan', async () => {
    const file = { file_url: 'u', file_type: 'pdf' as const, mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
    mockPlans.conversationId = null;
    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'Chat', mode: 'manual', messages: [], createdAt: 'x' }],
      activeConversationId: 'c1', positionMode: 'free_planning', selectedJobPositionId: 'jp-1', runningConversationIds: new Set(),
    });

    await useChatStore.getState().sendMessage('Sum it up', undefined, { preUploadedAttachments: [file] });

    expect(mockDeepAgentSendMessage).toHaveBeenCalledWith(
      'Sum it up', { agentIds: ['agent-a', 'agent-b'], origin: 'free_planning', attachments: [file] },
    );
  });

  it('makes the plan of its own conversation, whichever is on the screen, and opens it only from there', async () => {
    const navigate = vi.fn();
    setChatNavigate(navigate);
    const conversation = (id: string) => ({ id, title: 'Chat', mode: 'manual' as const, messages: [], createdAt: 'x' });
    const select = (id: string) => useChatStore.setState({
      activeConversationId: id, positionMode: 'free_planning', selectedJobPositionId: 'jp-1', runningConversationIds: new Set(),
    });
    useChatStore.setState({ conversations: [conversation('c1'), conversation('c2')] });
    mockPlans.conversationId = 'plan-of-another';

    select('c1');
    await useChatStore.getState().sendMessage('Plan it');
    expect(mockPlans.clear).toHaveBeenCalledTimes(1);
    expect(navigate).toHaveBeenCalledWith('/deep-agent/deep-conv-1');

    await useChatStore.getState().sendMessage('And this');
    expect(mockPlans.clear).toHaveBeenCalledTimes(1);
    expect(mockPlans.loadConversation).toHaveBeenCalledWith('deep-conv-1');

    navigate.mockClear();
    mockDeepAgentSendMessage.mockImplementationOnce(async () => { select('c2'); return 'deep-conv-1'; });
    await useChatStore.getState().sendMessage('Once more');
    expect(navigate).not.toHaveBeenCalled();
    clearChatNavigate();
  });
});
