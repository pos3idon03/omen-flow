import { describe, it, expect, beforeEach, vi } from 'vitest';

vi.mock('../../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn().mockResolvedValue({
    id: 'c1', title: 'New Chat', mode: 'auto',
    workflow_id: null, thread_id: null, created_at: new Date().toISOString(),
    job_position_id: null, conversation_type: null, agent_id: null,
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
    matched_workflow: { id: 'wf-routed', name: 'Routed Workflow', description: 'auto-routed' },
    alternatives: [],
    available_workflows: [],
  }),
  generateChatTitle: vi.fn().mockResolvedValue('Generated Title'),
}));

vi.mock('../../api/agents', () => ({
  streamAgentChat: vi.fn().mockReturnValue(new AbortController()),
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
import { streamAgentChat } from '../../api/agents';

describe('sendMessage follow-up preserves conversation context', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('uses workflowId from conversation metadata on follow-up when global state is cleared', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Invoice Processing', mode: 'auto',
        workflowId: 'wf-1',
        jobPositionId: 'jp-1',
        conversationType: 'workflow',
        threadId: 'th-1',
        messages: [
          { id: 'msg-1', role: 'user' as const, content: 'Process invoices', timestamp: new Date().toISOString() },
          { id: 'msg-2', role: 'assistant' as const, content: 'Done processing', timestamp: new Date().toISOString() },
        ],
        createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'auto',
      selectedWorkflowId: null,
      selectedJobPositionId: null,
      selectedAgentId: null,
      positionMode: 'workflows',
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

    await useChatStore.getState().sendMessage('What about the Q2 invoices?');

    expect(matchWorkflowRoute).not.toHaveBeenCalled();
    expect(startRun).toHaveBeenCalledWith('wf-1', 'What about the Q2 invoices?', 'th-1', undefined);
  });

  it('uses agentId from conversation metadata on follow-up when global state is cleared', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Fund Analysis', mode: 'auto',
        agentId: 'agent-1',
        jobPositionId: 'jp-1',
        conversationType: 'agent',
        threadId: 'th-agent',
        messages: [
          { id: 'msg-1', role: 'user' as const, content: 'Analyze fund performance', timestamp: new Date().toISOString() },
          { id: 'msg-2', role: 'assistant' as const, content: 'Fund analysis complete', timestamp: new Date().toISOString() },
        ],
        createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'auto',
      selectedWorkflowId: null,
      selectedJobPositionId: null,
      selectedAgentId: null,
      positionMode: 'workflows',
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

    await useChatStore.getState().sendMessage('What about Q3?');

    expect(matchWorkflowRoute).not.toHaveBeenCalled();
    expect(startRun).not.toHaveBeenCalled();
    expect(streamAgentChat).toHaveBeenCalledWith(
      'agent-1',
      'What about Q3?',
      expect.any(Function),
      expect.any(Function),
      expect.any(Function),
      'th-agent',
      undefined,
    );
  });

  it('passes jobPositionId from conversation to matchWorkflowRoute on auto-mode follow-up without workflow', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'auto',
        jobPositionId: 'jp-1',
        conversationType: 'workflow',
        messages: [
          { id: 'msg-1', role: 'user' as const, content: 'hello', timestamp: new Date().toISOString() },
          { id: 'msg-2', role: 'assistant' as const, content: 'hi', timestamp: new Date().toISOString() },
        ],
        createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'auto',
      selectedWorkflowId: null,
      selectedJobPositionId: null,
      selectedAgentId: null,
      positionMode: 'workflows',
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

  it('hydrate populates jobPositionId, agentId, conversationType from API', async () => {
    const { listConversations } = await import('../../api/history');
    (listConversations as ReturnType<typeof vi.fn>).mockResolvedValueOnce([
      {
        id: 'c1', title: 'Chat', mode: 'auto',
        workflow_id: 'wf-1', thread_id: 'th-1',
        created_at: new Date().toISOString(),
        job_position_id: 'jp-1',
        conversation_type: 'workflow',
        initial_query: 'hello',
        agent_id: null,
      },
      {
        id: 'c2', title: 'Agent Chat', mode: 'auto',
        workflow_id: null, thread_id: 'th-2',
        created_at: new Date().toISOString(),
        job_position_id: 'jp-2',
        conversation_type: 'agent',
        initial_query: 'analyze',
        agent_id: 'agent-1',
      },
    ]);

    useChatStore.setState({ conversations: [], activeConversationId: null });
    await useChatStore.getState().hydrate();

    const convs = useChatStore.getState().conversations;
    expect(convs).toHaveLength(2);

    expect(convs[0].jobPositionId).toBe('jp-1');
    expect(convs[0].conversationType).toBe('workflow');
    expect(convs[0].agentId).toBeUndefined();

    expect(convs[1].jobPositionId).toBe('jp-2');
    expect(convs[1].conversationType).toBe('agent');
    expect(convs[1].agentId).toBe('agent-1');
  });

  it('createConversation stores jobPositionId, agentId, conversationType on the local object', async () => {
    const { createConversation } = await import('../../api/history');
    (createConversation as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      id: 'c-new', title: 'New Chat', mode: 'auto',
      workflow_id: 'wf-1', thread_id: null,
      created_at: new Date().toISOString(),
      job_position_id: 'jp-1',
      conversation_type: 'workflow',
      initial_query: null,
      agent_id: null,
    });

    useChatStore.setState({
      conversations: [],
      activeConversationId: null,
      mode: 'auto',
      selectedWorkflowId: 'wf-1',
      selectedJobPositionId: 'jp-1',
      selectedAgentId: null,
      positionMode: 'workflows',
    });

    await useChatStore.getState().createConversation();

    const convs = useChatStore.getState().conversations;
    expect(convs).toHaveLength(1);
    expect(convs[0].jobPositionId).toBe('jp-1');
    expect(convs[0].conversationType).toBe('workflow');
  });
});
