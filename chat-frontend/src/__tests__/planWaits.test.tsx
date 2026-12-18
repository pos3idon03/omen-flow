import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { listApprovals } from '../api/approvals';
import { getDeepAgentConversation, getDeepAgentRunStatus, terminateDeepAgentRun, type DeepAgentSSEEvent } from '../api/deepAgent';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { approvalRow } from './approvalRow';
import { waitingPlan } from './waitingPlan';

const READ_ONLY = { saveDeepAgentMessage: vi.fn().mockResolvedValue({}) };
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));
vi.mock('../api/deepAgent', async (original) => ({
  ...(await original<typeof import('../api/deepAgent')>()),
  saveDeepAgentMessage: (...args: unknown[]) => READ_ONLY.saveDeepAgentMessage(...args),
  startDeepAgentRun: vi.fn().mockResolvedValue({ run_id: 'run-1', status: 'queued' }),
  getDeepAgentConversation: vi.fn(),
  getDeepAgentRunStatus: vi.fn(),
  terminateDeepAgentRun: vi.fn(),
}));

/** As `_say_it_waits` in the backend's `waiting_steps.py` sends it. */
const WAITS = {
  type: 'step_clarification' as const, questions: [], step: 2, agent_name: 'Writer',
  message: "This step is waiting for a reviewer's approval. It will continue once they answer.",
  waits_for_reviewer: { agent_id: 'a1', thread_id: 'step-thread' },
};
const PLAN = { reasoning: 'r', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: 'd', expected_input: '' }] };
const card = () => screen.queryByRole('group', { name: 'Waiting for a reviewer' });

let connections: { push: (event: DeepAgentSSEEvent, id?: string) => Promise<void>; close: () => void; from?: string }[];

function start() {
  vi.useRealTimers();
  vi.clearAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  connections = [];
  vi.mocked(listApprovals).mockResolvedValue({
    to_give: [], to_receive: [approvalRow({ thread_id: 'step-thread' })], done: [],
  });
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (_url, init) => {
    let out!: ReadableStreamDefaultController;
    const stream = new ReadableStream({ start: (c) => { out = c; } });
    connections.push({
      from: (init!.headers as Record<string, string>)['Last-Event-ID'],
      push: (event, id = '1-0') => act(async () => {
        out.enqueue(new TextEncoder().encode(`id: ${id}\ndata: ${JSON.stringify(event)}\n\n`));
        await new Promise((r) => setTimeout(r));
      }),
      close: () => out.close(),
    });
    return new Response(stream);
  });
  vi.mocked(getDeepAgentConversation).mockResolvedValue(waitingPlan(PLAN));
  useDeepAgentStore.setState({ ...useDeepAgentStore.getInitialState(), currentPlan: PLAN, planStatus: 'awaiting_approval', conversationId: 'c1' }, true);
}

async function execute() {
  await act(async () => { await useDeepAgentStore.getState().approvePlan(); });
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  return userEvent.setup();
}

async function waiting() {
  const user = await execute();
  await connections[0].push(WAITS, '7-0');
  return user;
}

it('a status of an agent changes nothing in a plan, which shows its steps itself', async () => {
  await start();
  await execute();
  await connections[0].push({ type: 'step_start', step: 1 });
  const before = document.body.textContent;
  await connections[0].push({ type: 'status', phase: 'tool', label: 'Reading web pages' } as unknown as DeepAgentSSEEvent);
  expect(document.body.textContent).toBe(before);
  expect(useDeepAgentStore.getState()).toMatchObject({ activeStep: 1, planStatus: 'executing' });
});

describe('the end of a plan', () => {
  beforeEach(start);

  it('that was stopped is not called complete', async () => {
    await execute();
    await connections[0].push({ type: 'terminated', message: 'Run cancelled by user.' });
    expect(screen.getByText('Stopped')).toBeInTheDocument();
    expect(screen.queryByText('Complete')).not.toBeInTheDocument();
  });

  it('is not known when the stream ends without a word each time', async () => {
    await execute();
    vi.useFakeTimers();
    for (let i = 0; i < 6; i++) {
      connections[i].close();
      await act(() => vi.advanceTimersByTimeAsync(60_000));
    }
    vi.useRealTimers();
    expect(connections).toHaveLength(6);
    expect(screen.queryByText('Complete')).not.toBeInTheDocument();
    expect(screen.getByText(/before the server said how this plan ended/)).toBeInTheDocument();
  });

  it.each([
    ['Stopped', 'Run was cancelled by user.', undefined], ['Error', 'Execution failed: x', { error: true }],
  ])('is the same after a reload: %s', async (badge, content, metadata) => {
    vi.mocked(getDeepAgentConversation).mockResolvedValue({
      id: 'c1', title: 't', status: 'failed',
      messages: [{ id: 'm', conversation_id: 'c1', role: 'system', content, message_type: 'execution_done', metadata }],
    });
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await act(() => useDeepAgentStore.getState().loadConversation('c1'));
    expect(screen.getByText(badge)).toBeInTheDocument();
  });

  it('after a step that failed: the step is shown as failed, the plan goes on and is not called complete', async () => {
    await execute();
    await connections[0].push({ type: 'step_start', step: 1 });
    await connections[0].push({ type: 'step_error', step: 1, content: 'The mail server said no.' });
    expect(screen.getByText('Step 1 failed')).toBeInTheDocument();
    expect(screen.queryByText('Step 1 result')).not.toBeInTheDocument();
    expect(screen.getByText('Executing plan...')).toBeInTheDocument();
    await connections[0].push({ type: 'step_done', step: 2, result: 'Sent.' });
    expect(screen.getByText('Step 2 result')).toBeInTheDocument();
    await connections[0].push({ type: 'done', summary: 'Completed 1 of 2 steps.', step_count: 2, completed_count: 1 });
    expect(screen.getByText('Not complete')).toBeInTheDocument();
    expect(screen.getByText('Completed 1 of 2 steps.')).toBeInTheDocument();
  });

  it('after a step that failed is the same after a reload', async () => {
    vi.mocked(getDeepAgentConversation).mockResolvedValue({
      id: 'c1', title: 't', status: 'completed',
      messages: [
        { id: 'm1', conversation_id: 'c1', role: 'system', content: 'Step 1 error: The mail server said no.', message_type: 'step_result', metadata: { step: 1, error: true } },
        { id: 'm2', conversation_id: 'c1', role: 'assistant', content: 'Sent.', message_type: 'step_result', metadata: { step: 2 } },
        { id: 'm3', conversation_id: 'c1', role: 'assistant', content: 'Completed 1 of 2 steps.', message_type: 'execution_done', metadata: { step_count: 2, completed_count: 1 } },
      ],
    });
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await act(() => useDeepAgentStore.getState().loadConversation('c1'));
    expect(screen.getByText('Step 1 failed')).toBeInTheDocument();
    expect(screen.getByText('Step 2 result')).toBeInTheDocument();
    expect(screen.getByText('Not complete')).toBeInTheDocument();
  });

  it('can be asked for while a step is at work', async () => {
    const user = await execute();
    vi.mocked(terminateDeepAgentRun).mockResolvedValue({ terminated: false, run_id: 'run-1', outcome: 'failed', message: 'I could not find out.' });
    await connections[0].push({ type: 'step_start', step: 1 });
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    expect(screen.getByRole('alert')).toHaveTextContent('I could not find out.');
    expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
  });
});

describe('a step of a plan that waits for a reviewer', () => {
  beforeEach(start);

  it('says who answers, and not that the agent needs more information', async () => {
    await waiting();
    expect(card()).toBeInTheDocument();
    expect(screen.getByText('Step 2: Writer waits for an approval.')).toBeInTheDocument();
    expect(screen.getByText('A member of Finance answers this.')).toBeInTheDocument();
    expect(screen.queryByText(/more information/)).not.toBeInTheDocument();
    expect(screen.queryByText('Executing plan...')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('goes on by itself after the answer', async () => {
    await waiting();
    await connections[0].push({ type: 'step_done', step: 2, result: 'Sent.' }, '8-0');
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByText('Sent.')).toBeInTheDocument();
  });

  it('connects again when the quiet stream was closed, and is not called complete', async () => {
    await waiting();
    vi.useFakeTimers();
    connections[0].close();
    await act(() => vi.advanceTimersByTimeAsync(2_100));
    vi.useRealTimers();
    expect(card()).toBeInTheDocument();
    expect(connections).toHaveLength(2);
    expect(connections[1].from).toBe('7-0');
  });

  it('is there again after a reload', async () => {
    vi.mocked(getDeepAgentConversation).mockResolvedValue({
      id: 'c1', title: 't', status: 'executing', messages: [
        { id: 'm', conversation_id: 'c1', role: 'system', content: 'run-1', message_type: 'message', metadata: { type: 'run_id', run_id: 'run-1' } },
      ],
    });
    vi.mocked(getDeepAgentRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'running', last_event_id: '7-0', last_event: WAITS });
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await act(() => useDeepAgentStore.getState().loadConversation('c1'));
    expect(await screen.findByText('Step 2: Writer waits for an approval.')).toBeInTheDocument();
  });

  it('can be stopped; the last event of the run says how it ended', async () => {
    const user = await waiting();
    vi.mocked(terminateDeepAgentRun).mockResolvedValue({ terminated: true, run_id: 'run-1', outcome: 'ended', message: 'Terminated' });
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    expect(terminateDeepAgentRun).toHaveBeenCalledWith('run-1');
    await connections[0].push({ type: 'terminated', message: 'Run cancelled by user. It may already be partly done.' }, '9-0');
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByText(/partly done/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Stop/ })).not.toBeInTheDocument();
  });

  it('can be left, and goes on', async () => {
    const user = await waiting();
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByText(/goes on by itself after the answer/)).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toBeEnabled();
    await user.click(screen.getByRole('button', { name: 'New' }));
    expect(terminateDeepAgentRun).not.toHaveBeenCalled();
  });

  it('is left with the reason when the run was over', async () => {
    const user = await waiting();
    vi.mocked(terminateDeepAgentRun).mockResolvedValue({ terminated: false, run_id: 'run-1', outcome: 'over', message: 'This run is over.' });
    await user.click(screen.getByRole('button', { name: 'Stop' }));
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByText('This run is over.')).toBeInTheDocument();
  });
});
