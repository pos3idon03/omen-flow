import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as api from '../api/deepAgent';
import type { DeepAgentMessage } from '../api/deepAgent';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { waitingPlan } from './waitingPlan';
import { useDeepAgentStore } from '../stores/deepAgentStore';

vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), startDeepAgentRun: vi.fn(), resumeDeepAgentRun: vi.fn(), subscribeDeepAgentRunEvents: vi.fn(),
  getDeepAgentRunStatus: vi.fn(), terminateDeepAgentRun: vi.fn(), createDeepAgentConversation: vi.fn(),
  saveDeepAgentMessage: vi.fn(), getDeepAgentConversation: vi.fn(),
}));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const PLAN = { reasoning: 'r', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: 'd', expected_input: '' }] };
const MINUTE = 60_000;
const s = () => useDeepAgentStore.getState();
const message = (minutesAgo: number, over: Partial<DeepAgentMessage>): DeepAgentMessage => ({
  id: `m-${minutesAgo}-${over.message_type}`, conversation_id: 'A', role: 'assistant', content: '', message_type: 'message',
  created_at: new Date(Date.now() - minutesAgo * MINUTE).toISOString(), ...over,
});
const plan = (ago: number) => message(ago, { content: JSON.stringify(PLAN), message_type: 'plan' });
const run = (ago: number, id = 'run-A') => message(ago, { role: 'system', content: id, metadata: { type: 'run_id', run_id: id } });
const end = (ago: number, run_id?: string, over: Partial<DeepAgentMessage> = {}) => message(ago, {
  content: 'All 1 steps completed.', message_type: 'execution_done', metadata: { step_count: 1, completed_count: 1, run_id }, ...over,
});
const status = (value: string, last_event?: api.DeepAgentSSEEvent) =>
  vi.mocked(api.getDeepAgentRunStatus).mockResolvedValue({ run_id: 'run-A', status: value, last_event_id: '7-0', last_event });

async function openPlan(stored: string, ...messages: DeepAgentMessage[]) {
  vi.mocked(api.getDeepAgentConversation).mockResolvedValue({ id: 'A', title: 'A', status: stored, messages });
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  await act(() => s().loadConversation('A'));
}

beforeEach(() => {
  vi.clearAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  vi.mocked(api.saveDeepAgentMessage).mockResolvedValue({} as never);
  vi.mocked(api.subscribeDeepAgentRunEvents).mockReturnValue(new AbortController());
});

describe('a plan after a reload', () => {
  it.each([
    ['completed', [run(200), end(190)], 'Complete'],
    ['completed', [run(200)], 'Ended'],
    ['failed', [run(200)], 'Error'],
    ['executing', [run(200), end(190)], 'Complete'],
  ])('that ended long ago is not at work: %s', async (stored, messages, badge) => {
    status('pending');
    await openPlan(stored, plan(201), ...messages);
    expect(screen.getByText(badge)).toBeInTheDocument();
    expect(screen.queryByText(/Executing/)).not.toBeInTheDocument();
    expect(api.subscribeDeepAgentRunEvents).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox')).toBeInTheDocument();
  });

  it.each([
    ['of which nobody knows the end', () => status('pending'), [run(200)]],
    ['whose state cannot be asked for', () => vi.mocked(api.getDeepAgentRunStatus).mockRejectedValue(new Error('Network Error')), [run(5)]],
  ])('%s says so, and can be asked for again', async (_what, given, messages) => {
    given();
    await openPlan('executing', plan(201), ...messages);
    expect(screen.getByText('Not known')).toBeInTheDocument();
    expect(screen.getByText(/not known whether this plan is still at work/)).toBeInTheDocument();
    expect(screen.queryByText(/Complete|Ended|Executing/)).not.toBeInTheDocument();
    status('running');
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(screen.queryByText(/not known whether/)).not.toBeInTheDocument();
  });

  it('is followed while it waits in the queue, also when an earlier one was completed', async () => {
    status('pending');
    await openPlan('completed', plan(100), run(99, 'run-old'), end(90), plan(3), run(2));
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(api.subscribeDeepAgentRunEvents).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.subscribeDeepAgentRunEvents).mock.calls[0][0]).toBe('run-A');
  });

  it.each([
    ['done', { type: 'done', summary: 'All done.', step_count: 1, completed_count: 1 }, 'Complete', 'All done.'],
    ['terminated', { type: 'terminated', message: 'Run cancelled.' }, 'Stopped', 'Run cancelled.'],
    ['error', { type: 'error', content: 'No model.' }, 'Error', 'No model.'],
  ])('that has just ended says how, before its conversation does: %s', async (value, last_event, badge, text) => {
    status(value, last_event as api.DeepAgentSSEEvent);
    await openPlan('executing', plan(6), run(5));
    expect(screen.getByText(badge)).toBeInTheDocument();
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(api.subscribeDeepAgentRunEvents).not.toHaveBeenCalled();
  });

  it('that waits for an answer can be answered', async () => {
    status('running', { type: 'execution_paused', paused_at_step: 1, remaining_steps: [], accumulated_context: 'So far' });
    vi.mocked(api.resumeDeepAgentRun).mockResolvedValue({ run_id: 'run-B', status: 'queued' });
    await openPlan('executing', plan(60 * 26), run(60 * 25), message(60 * 25, {
      content: JSON.stringify({ message: 'Which city?', questions: [], step: 1 }),
    }));
    expect(screen.getByText('Agent needs info')).toBeInTheDocument();
    await userEvent.type(screen.getByRole('textbox'), 'Athens{Enter}');
    expect(api.resumeDeepAgentRun).toHaveBeenCalledWith(PLAN, 'A', expect.anything(), 1, 'Athens', 'So far', undefined);
  });
});

describe('a newer plan after a reload, when an older one has ended since', () => {
  const both = (...ends: DeepAgentMessage[]) => [plan(100), run(99, 'run-old'), plan(50), run(49), ...ends];

  it.each([['that names its run', 'run-old'], ['of older data', undefined]])('is followed while it is at work: an end %s', async (_what, id) => {
    status('running');
    await openPlan('completed', ...both(end(10, id)));
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(vi.mocked(api.subscribeDeepAgentRunEvents).mock.calls.map(([runId]) => runId)).toEqual(['run-A']);
  });

  it('shows its own end, without asking', async () => {
    await openPlan('completed', ...both(end(20, 'run-A'), end(10, 'run-old', { role: 'system', content: 'Run was cancelled by user.' })));
    expect(s().planStatus).toBe('done');
    expect(api.getDeepAgentRunStatus).not.toHaveBeenCalled();
  });

  it('shows its own end also when that was saved before its run', async () => {
    await openPlan('completed', plan(50), end(50, 'run-A'), run(49));
    expect(s().planStatus).toBe('done');
    expect(api.getDeepAgentRunStatus).not.toHaveBeenCalled();
  });

  it('is not done because the older one is, when its own end is not known', async () => {
    status('pending');
    await openPlan('completed', ...both(end(10, 'run-old')).map((m) => ({ ...m, created_at: new Date(Date.now() - 200 * MINUTE).toISOString() })));
    expect(screen.getByText('Not known')).toBeInTheDocument();
  });

  it('shows an end of older data once, and takes how it ended from the server', async () => {
    status('done', { type: 'done', summary: 'All 1 steps completed.', step_count: 1, completed_count: 1 });
    await openPlan('completed', plan(50), run(49), end(10));
    expect(screen.getAllByText('All 1 steps completed.')).toHaveLength(1);
    expect(screen.getByText('Complete')).toBeInTheDocument();
  });

  it('uses an end of older data when the server does not answer', async () => {
    vi.mocked(api.getDeepAgentRunStatus).mockRejectedValue(new Error('Network Error'));
    await openPlan('executing', plan(50), run(49), end(10));
    expect(screen.getByText('Complete')).toBeInTheDocument();
  });
});

describe('a plan whose page is opened again', () => {
  const onScreen = (over: object) => useDeepAgentStore.setState({ conversationId: 'A', currentPlan: PLAN, runId: 'run-A', ...over });

  it('keeps its question, without asking the server', async () => {
    onScreen({ planStatus: 'awaiting_step_clarification', pausedExecution: { pausedAtStep: 1, remainingSteps: [], accumulatedContext: '' } });
    await act(async () => { render(<MemoryRouter><DeepAgentChat /></MemoryRouter>); });
    expect(screen.getByText('Agent needs info')).toBeInTheDocument();
    expect(api.getDeepAgentRunStatus).not.toHaveBeenCalled();
  });

  it('is asked for again when its stream was lost', async () => {
    onScreen({ planStatus: 'error', error: 'The connection to the server was lost.' });
    status('running');
    vi.mocked(api.getDeepAgentConversation).mockResolvedValue({ id: 'A', title: 'A', status: 'executing', messages: [plan(6), run(5)] });
    await act(async () => { render(<MemoryRouter><DeepAgentChat /></MemoryRouter>); });
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(screen.queryByText(/was lost/)).not.toBeInTheDocument();
  });
});

it('a start on whose way the connection was lost does not say that it failed', async () => {
  useDeepAgentStore.setState({ conversationId: 'A', currentPlan: PLAN, planStatus: 'awaiting_approval' });
  vi.mocked(api.getDeepAgentConversation).mockResolvedValue(waitingPlan(PLAN));
  vi.mocked(api.startDeepAgentRun).mockRejectedValue(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
  await s().approvePlan();
  expect(s().error).toMatch(/The server may have received this/);
});
