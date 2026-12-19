import { describe, it, expect, beforeEach, vi } from 'vitest';

vi.mock('../api/deepAgent', () => ({
  startPlanning: vi.fn().mockResolvedValue({ run_id: 'run-0', status: 'queued' }),
  startDeepAgentRun: vi.fn().mockResolvedValue({ run_id: 'run-1', status: 'queued' }),
  resumeDeepAgentRun: vi.fn().mockResolvedValue({ run_id: 'run-2', status: 'queued' }),
  subscribeDeepAgentRunEvents: vi.fn().mockReturnValue(new AbortController()),
  getDeepAgentRunStatus: vi.fn().mockResolvedValue({ run_id: 'run-1', status: 'running' }),
  terminateDeepAgentRun: vi.fn().mockResolvedValue({ terminated: true, run_id: 'run-1', message: '' }),
  createDeepAgentConversation: vi.fn().mockResolvedValue({
    id: 'conv-1', title: 'Test', status: 'planning', messages: [],
  }),
}));

import { useDeepAgentStore } from '../stores/deepAgentStore';
import { startPlanning } from '../api/deepAgent';

describe('Deep Agent origin propagation', () => {
  beforeEach(() => {
    useDeepAgentStore.getState().reset();
    vi.clearAllMocks();
  });

  it('defaults origin to deep_agent when not specified', async () => {
    await useDeepAgentStore.getState().sendMessage('test intent');

    expect(startPlanning).toHaveBeenCalledTimes(1);
    const args = vi.mocked(startPlanning).mock.calls[0];
    expect(args[3]!.origin).toBe('deep_agent');
  });

  it('passes free_planning origin when specified', async () => {
    await useDeepAgentStore.getState().sendMessage('test intent', { agentIds: ['agent-1'], origin: 'free_planning' });

    expect(startPlanning).toHaveBeenCalledTimes(1);
    const args = vi.mocked(startPlanning).mock.calls[0];
    expect(args[3]).toMatchObject({ agentIds: ['agent-1'], origin: 'free_planning' });
  });

  it('stores origin in state', async () => {
    await useDeepAgentStore.getState().sendMessage('test', { origin: 'free_planning' });

    expect(useDeepAgentStore.getState().origin).toBe('free_planning');
  });

  it('resets origin on reset', async () => {
    await useDeepAgentStore.getState().sendMessage('test', { origin: 'free_planning' });
    useDeepAgentStore.getState().reset();

    expect(useDeepAgentStore.getState().origin).toBeNull();
  });
});
