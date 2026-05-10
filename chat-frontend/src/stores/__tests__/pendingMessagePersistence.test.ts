import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

const ACTIVE_RUN_STORAGE_KEY = 'chat-active-run';

vi.mock('../../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn().mockResolvedValue({
    id: 'c1', title: 'New Chat', mode: 'manual',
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
  resumeRun: vi.fn().mockResolvedValue({ run_id: 'run-2', thread_id: 'th-1', status: 'queued' }),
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
import { saveMessage } from '../../api/history';

describe('pending message persistence', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'manual',
        workflowId: 'wf-1', messages: [], createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      mode: 'manual',
      selectedWorkflowId: 'wf-1',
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
    });
  });

  it('saves a pending message to DB immediately on sendMessage', async () => {
    await useChatStore.getState().sendMessage('Run analysis');

    expect(saveMessage).toHaveBeenCalledWith('c1', expect.objectContaining({
      query: 'Run analysis',
      response: '',
      message_type: 'pending',
    }));
  });

  it('includes messageRecordId in persisted active run', async () => {
    await useChatStore.getState().sendMessage('Run analysis');

    const persisted = JSON.parse(localStorage.getItem(ACTIVE_RUN_STORAGE_KEY)!);
    expect(persisted.messageRecordId).toBe('msg-db-1');
    expect(persisted.message).toBe('Run analysis');
  });

  it('saves pending message on resumeInterrupt', async () => {
    useChatStore.setState({
      conversations: [{
        id: 'c1', title: 'Chat', mode: 'manual',
        workflowId: 'wf-1', interruptWorkflowId: 'wf-1',
        threadId: 'th-1',
        messages: [
          { id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() },
          { id: 'i1', role: 'interrupt', content: 'Need input', timestamp: new Date().toISOString() },
        ],
        createdAt: new Date().toISOString(),
      }],
      activeConversationId: 'c1',
      interruptPending: true,
    });

    await useChatStore.getState().resumeInterrupt('yes, proceed');

    expect(saveMessage).toHaveBeenCalledWith('c1', expect.objectContaining({
      query: 'yes, proceed',
      response: '',
      message_type: 'pending',
    }));
  });
});
