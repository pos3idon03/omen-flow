import { describe, it, expect, beforeEach, vi } from 'vitest';

vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn().mockReturnValue(new AbortController()),
  startDeepAgentRun: vi.fn().mockResolvedValue({ run_id: 'run-1', status: 'queued' }),
  resumeDeepAgentRun: vi.fn().mockResolvedValue({ run_id: 'run-2', status: 'queued' }),
  subscribeDeepAgentRunEvents: vi.fn().mockReturnValue(new AbortController()),
  getDeepAgentRunStatus: vi.fn().mockResolvedValue({ run_id: 'run-1', status: 'running' }),
  terminateDeepAgentRun: vi.fn().mockResolvedValue({ terminated: true, run_id: 'run-1', message: '' }),
  createDeepAgentConversation: vi.fn().mockResolvedValue({
    id: 'conv-1', title: 'Test', status: 'planning', messages: [],
  }),
  saveDeepAgentMessage: vi.fn().mockResolvedValue({
    id: 'msg-1', conversation_id: 'conv-1', role: 'user', content: 'hi', message_type: 'message',
  }),
}));

import { useDeepAgentStore } from '../stores/deepAgentStore';
import { streamDeepAgentPlan, startDeepAgentRun, resumeDeepAgentRun } from '../api/deepAgent';

describe('Deep Agent origin propagation', () => {
  beforeEach(() => {
    useDeepAgentStore.getState().reset();
    vi.clearAllMocks();
  });

  it('defaults origin to deep_agent when not specified', async () => {
    await useDeepAgentStore.getState().sendMessage('test intent');

    expect(streamDeepAgentPlan).toHaveBeenCalledTimes(1);
    const args = (streamDeepAgentPlan as ReturnType<typeof vi.fn>).mock.calls[0];
    // streamDeepAgentPlan(intent, history, onEvent, onError, onDone, conversationId, agentIds, origin)
    expect(args[7]).toBe('deep_agent');
  });

  it('passes free_planning origin when specified', async () => {
    await useDeepAgentStore.getState().sendMessage('test intent', ['agent-1'], 'free_planning');

    expect(streamDeepAgentPlan).toHaveBeenCalledTimes(1);
    const args = (streamDeepAgentPlan as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(args[7]).toBe('free_planning');
  });

  it('stores origin in state', async () => {
    await useDeepAgentStore.getState().sendMessage('test', undefined, 'free_planning');

    expect(useDeepAgentStore.getState().origin).toBe('free_planning');
  });

  it('resets origin on reset', async () => {
    await useDeepAgentStore.getState().sendMessage('test', undefined, 'free_planning');
    useDeepAgentStore.getState().reset();

    expect(useDeepAgentStore.getState().origin).toBeNull();
  });
});
