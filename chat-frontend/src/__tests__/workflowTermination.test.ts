import { describe, it, expect, beforeEach, vi, type Mock } from 'vitest';

vi.mock('../api/history', () => ({
  listConversations: vi.fn().mockResolvedValue([]),
  createConversation: vi.fn().mockResolvedValue({ id: 'c1', title: 'New Chat', mode: 'manual', created_at: '2026-01-01T00:00:00Z' }),
  updateConversation: vi.fn().mockResolvedValue({}),
  deleteConversation: vi.fn(),
  fetchMessages: vi.fn().mockResolvedValue({ messages: [], has_more: false }),
  updateMessage: vi.fn().mockResolvedValue({}),
}));

vi.mock('../api/runs', () => ({
  startRun: vi.fn().mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1' }),
  resumeRun: vi.fn().mockResolvedValue({ run_id: 'run-2', thread_id: 'thread-1' }),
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
    runningConversationIds: new Set(),
  });
}

describe('workflow error/terminated event handling', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    dropRuns();
    localStorage.clear();
    resetStore();
  });

  describe('_executeWorkflow', () => {
    it('shows system message on error event', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (followRun as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
        selectedWorkflowId: null,
        selectedJobPositionId: null,
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', { name: 'Test Workflow' });

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      capturedOnEvent!({ type: 'error', message: 'CancelledError()' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toMatch(/^Error: /);
      expect(systemMsgs[0].content).toContain('CancelledError()');
    });

    it('shows system message on terminated event', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (followRun as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [{ id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() }],
            createdAt: '2026-01-01T00:00:00Z',
          },
        ],
        activeConversationId: 'c1',
      });

      useChatStore.getState()._executeWorkflow('wf-1', 'start', { name: 'Test Workflow' });

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      capturedOnEvent!({ type: 'terminated', thread_id: 'thread-1' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toContain('may already be partly done');
    });

  });

  describe('resumeInterrupt', () => {
    it('shows system message on error event during resume', async () => {
      let capturedOnEvent: ((e: SSEEvent) => void) | null = null;
      (followRun as Mock).mockImplementation(
        (_runId: string, onEvent: (e: SSEEvent) => void) => {
          capturedOnEvent = onEvent;
          return new AbortController();
        },
      );

      useChatStore.setState({
        conversations: [
          {
            id: 'c1',
            title: 'Test Chat',
            mode: 'manual' as const,
            messages: [
              { id: 'u1', role: 'user', content: 'start', timestamp: new Date().toISOString() },
              { id: 'i1', role: 'interrupt', content: 'Need input', timestamp: new Date().toISOString() },
            ],
            createdAt: '2026-01-01T00:00:00Z',
            threadId: 'thread-1',
            workflowId: 'wf-1',
          },
        ],
        activeConversationId: 'c1',
      });

      await useChatStore.getState().resumeInterrupt('yes, proceed');

      await vi.waitFor(() => expect(capturedOnEvent).not.toBeNull());

      capturedOnEvent!({ type: 'error', message: 'Graph execution failed' } as SSEEvent);

      const conv = useChatStore.getState().conversations.find((c) => c.id === 'c1');
      const systemMsgs = conv!.messages.filter((m) => m.role === 'system');
      expect(systemMsgs).toHaveLength(1);
      expect(systemMsgs[0].content).toMatch(/^Error: /);
      expect(systemMsgs[0].content).toContain('Graph execution failed');
    });
  });
});
