import { describe, expect, it, vi, beforeEach } from 'vitest';
import { useDeepAgentStore } from '../deepAgentStore';

const mockGetConversation = vi.fn();
const mockGetRunStatus = vi.fn();

vi.mock('../../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(),
  streamDeepAgentExecute: vi.fn(),
  startDeepAgentRun: vi.fn(),
  resumeDeepAgentRun: vi.fn(),
  subscribeDeepAgentRunEvents: vi.fn(),
  getDeepAgentRunStatus: (...args: unknown[]) => mockGetRunStatus(...args),
  terminateDeepAgentRun: vi.fn().mockResolvedValue({ terminated: true }),
  createDeepAgentConversation: vi.fn(),
  saveDeepAgentMessage: vi.fn().mockResolvedValue({}),
  getDeepAgentConversation: (...args: unknown[]) => mockGetConversation(...args),
}));

describe('deepAgentStore — loadConversation hydration', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useDeepAgentStore.getState().reset();
  });

  it('hydrates step_result messages with rawOutput from metadata', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-1',
      title: 'Test',
      status: 'completed',
      messages: [
        {
          id: 'm1',
          conversation_id: 'conv-1',
          role: 'user',
          content: 'Analyze the market',
          message_type: 'message',
          created_at: '2026-04-27T10:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'conv-1',
          role: 'assistant',
          content: 'Market analysis summary',
          message_type: 'step_result',
          metadata: {
            step: 1,
            agent_name: 'Research Agent',
            raw_output: 'Full detailed market analysis with many data points...',
          },
          created_at: '2026-04-27T10:00:01Z',
        },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-1');

    const state = useDeepAgentStore.getState();
    expect(state.messages.length).toBe(2);

    const stepMsg = state.messages.find((m) => m.messageType === 'step_result');
    expect(stepMsg).toBeDefined();
    expect(stepMsg!.content).toBe('Market analysis summary');
    expect(stepMsg!.rawOutput).toBe('Full detailed market analysis with many data points...');
    expect(stepMsg!.metadata?.step).toBe(1);
  });

  it('hydrates execution_done messages', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-2',
      title: 'Test',
      status: 'completed',
      messages: [
        {
          id: 'm1',
          conversation_id: 'conv-2',
          role: 'user',
          content: 'Do analysis',
          message_type: 'message',
          created_at: '2026-04-27T10:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'conv-2',
          role: 'assistant',
          content: 'Step 1 summary',
          message_type: 'step_result',
          metadata: { step: 1 },
          created_at: '2026-04-27T10:00:01Z',
        },
        {
          id: 'm3',
          conversation_id: 'conv-2',
          role: 'assistant',
          content: 'All 1 steps completed.',
          message_type: 'execution_done',
          metadata: { step_count: 1, completed_count: 1 },
          created_at: '2026-04-27T10:00:02Z',
        },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-2');

    const state = useDeepAgentStore.getState();
    expect(state.messages.length).toBe(3);
    expect(state.planStatus).toBe('done');

    const doneMsg = state.messages.find((m) => m.messageType === 'execution_done');
    expect(doneMsg).toBeDefined();
    expect(doneMsg!.content).toBe('All 1 steps completed.');
    expect(doneMsg!.metadata?.step_count).toBe(1);
    expect(doneMsg!.metadata?.completed_count).toBe(1);
  });

  it('filters out run_id system messages from visible messages', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-3',
      title: 'Test',
      status: 'completed',
      messages: [
        {
          id: 'm1',
          conversation_id: 'conv-3',
          role: 'user',
          content: 'Do work',
          message_type: 'message',
          created_at: '2026-04-27T10:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'conv-3',
          role: 'system',
          content: 'run-abc123',
          message_type: 'message',
          metadata: { type: 'run_id', run_id: 'run-abc123' },
          created_at: '2026-04-27T10:00:01Z',
        },
        {
          id: 'm3',
          conversation_id: 'conv-3',
          role: 'assistant',
          content: 'All done.',
          message_type: 'execution_done',
          metadata: { step_count: 1, completed_count: 1 },
          created_at: '2026-04-27T10:00:02Z',
        },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-3');

    const state = useDeepAgentStore.getState();
    expect(state.messages.length).toBe(2);
    expect(state.messages.every((m) => (m.metadata as Record<string, unknown>)?.type !== 'run_id')).toBe(true);
  });

  it('sets status to done when execution_done messages exist without explicit status', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-4',
      title: 'Test',
      status: 'planning',
      messages: [
        {
          id: 'm1',
          conversation_id: 'conv-4',
          role: 'user',
          content: 'Do work',
          message_type: 'message',
          created_at: '2026-04-27T10:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'conv-4',
          role: 'assistant',
          content: 'All 2 steps completed.',
          message_type: 'execution_done',
          metadata: { step_count: 2, completed_count: 2 },
          created_at: '2026-04-27T10:00:02Z',
        },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-4');

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('done');
  });

  it('hydrates step_result without raw_output (error steps)', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-5',
      title: 'Test',
      status: 'failed',
      messages: [
        {
          id: 'm1',
          conversation_id: 'conv-5',
          role: 'user',
          content: 'Do work',
          message_type: 'message',
          created_at: '2026-04-27T10:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'conv-5',
          role: 'system',
          content: 'Step 1 error: Step timed out after 300s.',
          message_type: 'step_result',
          metadata: { step: 1, error: true },
          created_at: '2026-04-27T10:00:01Z',
        },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-5');

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('error');

    const errMsg = state.messages.find((m) => m.messageType === 'step_result');
    expect(errMsg).toBeDefined();
    expect(errMsg!.role).toBe('system');
    expect(errMsg!.rawOutput).toBeUndefined();
    expect(errMsg!.metadata?.error).toBe(true);
  });

  it('hydrates full conversation with plan, steps, and done', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-6',
      title: 'Hotel business plan',
      status: 'completed',
      messages: [
        {
          id: 'm1',
          conversation_id: 'conv-6',
          role: 'user',
          content: 'Create a business plan for a hotel',
          message_type: 'message',
          created_at: '2026-04-27T10:00:00Z',
        },
        {
          id: 'm2',
          conversation_id: 'conv-6',
          role: 'assistant',
          content: JSON.stringify({
            reasoning: 'Will research then create plan',
            steps: [
              { step_number: 1, agent_id: 'a1', agent_name: 'Researcher', description: 'Research market', expected_input: 'hotel Greece' },
              { step_number: 2, agent_id: 'a2', agent_name: 'Planner', description: 'Create plan', expected_input: 'business plan' },
            ],
          }),
          message_type: 'plan',
          created_at: '2026-04-27T10:00:01Z',
        },
        {
          id: 'm3',
          conversation_id: 'conv-6',
          role: 'assistant',
          content: 'Market analysis shows strong growth in Greek hotel industry.',
          message_type: 'step_result',
          metadata: {
            step: 1,
            agent_name: 'Researcher',
            raw_output: 'Very detailed market analysis with charts and numbers...',
          },
          created_at: '2026-04-27T10:00:02Z',
        },
        {
          id: 'm4',
          conversation_id: 'conv-6',
          role: 'assistant',
          content: 'Comprehensive 15-year business plan created.',
          message_type: 'step_result',
          metadata: {
            step: 2,
            agent_name: 'Planner',
            raw_output: 'Full business plan document with financial projections...',
          },
          created_at: '2026-04-27T10:00:03Z',
        },
        {
          id: 'm5',
          conversation_id: 'conv-6',
          role: 'assistant',
          content: 'All 2 steps completed.',
          message_type: 'execution_done',
          metadata: { step_count: 2, completed_count: 2 },
          created_at: '2026-04-27T10:00:04Z',
        },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-6');

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('done');
    expect(state.messages.length).toBe(5);

    expect(state.messages[0].messageType).toBe('message');
    expect(state.messages[1].messageType).toBe('plan');
    expect(state.messages[1].plan?.steps.length).toBe(2);
    expect(state.messages[2].messageType).toBe('step_result');
    expect(state.messages[2].rawOutput).toBe('Very detailed market analysis with charts and numbers...');
    expect(state.messages[3].messageType).toBe('step_result');
    expect(state.messages[3].rawOutput).toBe('Full business plan document with financial projections...');
    expect(state.messages[4].messageType).toBe('execution_done');
  });
});
