import { beforeEach, describe, expect, it, vi } from 'vitest';
import { followers, happens, planApi, planOf, restart } from '../../__tests__/planServer';
import { toQuestions, useDeepAgentStore } from '../deepAgentStore';

vi.mock('../../api/deepAgent', async () => (await import('../../__tests__/planServer')).planApi);

const s = () => useDeepAgentStore.getState();
const flush = () => new Promise((r) => setTimeout(r, 0));
const ofType = (type: string) => s().messages.find((m) => m.messageType === type)!;

async function send(text = 'Test', options = {}) {
  await s().sendMessage(text, options);
  await flush();
}
async function approved() {
  await send();
  await happens({ type: 'plan', plan: planOf('plan') });
  await s().approvePlan();
}

beforeEach(() => {
  restart();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
});

describe('deepAgentStore', () => {
  it('sendMessage creates a conversation and asks for a plan', async () => {
    await send('Hello agent');
    expect(s()).toMatchObject({ conversationId: 'A', planStatus: 'planning', running: true, runId: 'run-1' });
    expect(s().messages).toMatchObject([{ role: 'user', content: 'Hello agent' }]);
    expect(planApi.startPlanning).toHaveBeenCalledTimes(1);
  });

  it('sendMessage gives the files to the plan and keeps them with the message', async () => {
    const file = { file_url: 'u', file_type: 'pdf' as const, mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
    await send('Sum it up', { attachments: [file] });
    expect(planApi.startPlanning.mock.calls[0][3]).toMatchObject({ attachments: [file] });
    expect(s().messages[0].metadata).toEqual({ query_attachments: [file] });
  });

  it('sendMessage does not send empty text', async () => {
    await send('   ');
    expect(s().messages).toEqual([]);
    expect(planApi.createDeepAgentConversation).not.toHaveBeenCalled();
  });

  it('sendMessage sets error on conversation creation failure, and gives the text back', async () => {
    planApi.createDeepAgentConversation.mockRejectedValue(new Error('DB down'));
    await send();
    expect(s()).toMatchObject({ planStatus: 'error', error: 'Failed to create conversation', returned: { text: 'Test' } });
  });

  it('approvePlan does nothing without a plan', async () => {
    await s().approvePlan();
    expect(planApi.startDeepAgentRun).not.toHaveBeenCalled();
  });

  it('rejectPlan says what to change, and asks for another plan', async () => {
    await send();
    await happens({ type: 'plan', plan: planOf('old') });
    s().rejectPlan('Use a different agent');
    await flush();
    expect(s()).toMatchObject({ planStatus: 'planning', currentPlan: null });
    expect(s().messages[s().messages.length - 1]).toMatchObject({ content: 'Use a different agent', messageType: 'plan_feedback' });
    expect(planApi.startPlanning.mock.calls[1].slice(0, 2)).toEqual(['A', 'Use a different agent']);
    expect(planApi.startPlanning.mock.calls[1][3]).toMatchObject({ isFeedback: true });
  });

  it('reset clears all state, and follows nothing any more', async () => {
    await send();
    s().reset();
    expect(s()).toMatchObject({ messages: [], currentPlan: null, planStatus: 'idle', conversationId: null, error: null, running: false });
    expect(followers[0].controller.signal.aborted).toBe(true);
  });

  it('keeps the first request when the person answers a question', async () => {
    await send('First request');
    await happens({ type: 'clarification', message: 'Which?', questions: [] });
    await send('Follow-up');
    expect(s().originalIntent).toBe('First request');
    expect(planApi.startPlanning.mock.calls.map((call) => call[1])).toEqual(['First request', 'Follow-up']);
  });

  it('takes odd values of the model as text', async () => {
    await send();
    await happens({ type: 'clarification', message: { detail: 'Need more info' }, questions: [{ query: 'Which one?' }, 'Normal question'] } as never);
    expect(typeof ofType('clarification').content).toBe('string');
    expect(ofType('clarification').questions!.every((q) => typeof q.question === 'string')).toBe(true);
    await send();
    const plan = planOf('Will search');
    await happens({ type: 'plan', plan: { ...plan, reasoning: { why: 'x' }, steps: [{ ...plan.steps[0], expected_input: { query: 'q' } }] } } as never);
    expect(typeof ofType('plan').content).toBe('string');
    await s().approvePlan();
    await happens({ type: 'step_done', step: 1, result: { to: 'user@test.com' } } as never);
    expect(ofType('step_result').content).toContain('user@test.com');
  });

  it('marks a step that was stopped for doing nothing', async () => {
    await approved();
    await happens({ type: 'step_done', step: 1, result: 'Half of it', went_idle: true });
    expect(ofType('step_result').metadata).toEqual({ step: 1, went_idle: true });
  });

  it('loadConversation hydrates messages from the API', async () => {
    planApi.getDeepAgentConversation.mockResolvedValue({
      id: 'conv-99',
      title: 'Loaded conv',
      status: 'completed',
      messages: [
        { id: 'm1', conversation_id: 'conv-99', role: 'user', content: 'Find places', message_type: 'message', created_at: '2026-04-27T10:00:00Z' },
        {
          id: 'm2', conversation_id: 'conv-99', role: 'assistant',
          content: JSON.stringify({ reasoning: 'Will search', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Searcher', description: 'Search', expected_input: '' }] }),
          message_type: 'plan', created_at: '2026-04-27T10:00:01Z',
        },
        { id: 'm3', conversation_id: 'conv-99', role: 'assistant', content: 'Results found.', message_type: 'step_result', metadata: { step: 1 }, created_at: '2026-04-27T10:00:02Z' },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-99');

    const state = useDeepAgentStore.getState();
    expect(state.conversationId).toBe('conv-99');
    expect(state.messages.length).toBe(3);
    expect(state.messages[0].role).toBe('user');
    expect(state.messages[1].messageType).toBe('plan');
    expect(state.messages[1].plan).toBeDefined();
    expect(state.messages[1].plan!.steps.length).toBe(1);
    expect(state.planStatus).toBe('done');
  });

  it('loadConversation says when it fails', async () => {
    planApi.getDeepAgentConversation.mockRejectedValue(new Error('Network error'));
    await s().loadConversation('bad-id');
    expect(s()).toMatchObject({ error: 'Failed to load conversation', planStatus: 'error', running: false });
  });

  describe('reconnectRun', () => {
    it.each([['done', 'done'], ['error', 'error'], ['terminated', 'stopped']])('shows a run that is over: %s', async (status, planStatus) => {
      planApi.getDeepAgentRunStatus.mockResolvedValue({ run_id: 'run-1', status });
      await s().reconnectRun('run-1');
      expect(s()).toMatchObject({ planStatus, running: false, runId: null });
      expect(followers).toEqual([]);
    });

    it('follows one that is at work', async () => {
      planApi.getDeepAgentRunStatus.mockResolvedValue({ run_id: 'run-1', status: 'running', last_event_id: 'evt-5' });
      await s().reconnectRun('run-1');
      expect(s()).toMatchObject({ planStatus: 'executing', running: true });
      expect(followers.map((f) => f.runId)).toEqual(['run-1']);
    });

    it('says that the state is not known when it cannot be asked for, and keeps the run', async () => {
      planApi.getDeepAgentRunStatus.mockRejectedValue(new Error('Network Error'));
      useDeepAgentStore.setState({ runId: 'run-1', planStatus: 'executing', running: true });
      await s().reconnectRun('run-1');
      expect(s()).toMatchObject({ planStatus: 'unknown', running: false, runId: 'run-1' });
    });
  });
});

describe('toQuestions', () => {
  it('turns old string questions into questions without options', () => {
    expect(toQuestions(['Which city?', 'Budget?'])).toEqual([
      { question: 'Which city?', options: [], multi_select: false },
      { question: 'Budget?', options: [], multi_select: false },
    ]);
  });

  it('keeps questions with options, and makes odd option values text', () => {
    expect(toQuestions([{ question: 'Which city?', options: ['Athens', 2] }, { question: 'Why?' }])).toEqual([
      { question: 'Which city?', options: ['Athens', '2'], multi_select: false },
      { question: 'Why?', options: [], multi_select: false },
    ]);
  });

  it('drops questions without text and things that are no question', () => {
    expect(toQuestions(['', '  ', null, { question: ' ' }, { query: 'x' }, 'Budget?'])).toEqual([
      { question: 'Budget?', options: [], multi_select: false },
    ]);
  });

  it('offers each option once', () => {
    expect(toQuestions([{ question: 'Which city?', options: ['Athens', 'Patras', 'Athens', '', 2, '2'] }])).toEqual([
      { question: 'Which city?', options: ['Athens', 'Patras', '2'], multi_select: false },
    ]);
  });

  it('keeps multi select only when it is true and there are two options or more', () => {
    expect(
      toQuestions([
        { question: 'Which cities?', options: ['Athens', 'Patras'], multi_select: true },
        { question: 'One city?', options: ['Athens', 'Athens'], multi_select: true },
        { question: 'Which cuisines?', options: ['Greek', 'Italian'], multi_select: 'true' },
        { question: 'Budget?', multi_select: true },
      ]).map((q) => q.multi_select),
    ).toEqual([true, false, false, false]);
  });

  it('has none when there are none', () => {
    expect(toQuestions(undefined)).toEqual([]);
  });
});
