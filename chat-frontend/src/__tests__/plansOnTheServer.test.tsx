import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { withdrawRequest } from '../api/runs';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import UnsentStops from '../components/shared/UnsentStops';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { connect, followers, happens, planApi, planOf, put, refused, restart, runs, stored } from './planServer';

// A plan is made and carried out on the server. The page only shows it, however often it goes away.

vi.mock('../api/deepAgent', async () => (await import('./planServer')).planApi);
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', async (original) => ({ ...(await original<object>()), withdrawRequest: vi.fn() }));

const s = () => useDeepAgentStore.getState();
const PLAN = planOf('Write it');
const ASKS = { type: 'clarification' as const, message: 'Tell me more', questions: [] };
const FILE = { original_name: 'a.pdf', mime_type: 'application/pdf', file_url: 'u', file_type: 'pdf' as const };
const box = () => screen.getByRole('textbox', { name: 'Message' });
const button = (name: string) => screen.getByRole('button', { name });
const said = () => s().messages.filter((m) => m.role === 'user').map((m) => m.content);
const lost = async () => { throw Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }); };

const ask = (text = 'Write it', options = {}) => act(async () => { await s().sendMessage(text, options); });
async function reload() {
  act(() => useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true));
  await act(() => s().loadConversation('A'));
}
async function open() {
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  await ask();
}
async function approved() {
  await open();
  await happens({ type: 'plan', plan: PLAN });
  await userEvent.click(button('Approve Plan'));
}
async function stepAsks() {
  await approved();
  await happens({ type: 'step_clarification', step: 1, message: 'Which city?', questions: [] });
  await happens({ type: 'execution_paused', paused_at_step: 1, remaining_steps: [], accumulated_context: 'So far' });
}

beforeEach(() => {
  restart();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  vi.mocked(withdrawRequest).mockReset();
});
afterEach(() => vi.useRealTimers());

describe('a page that opens the conversation', () => {
  it('shows that a plan is being made, and then the plan', async () => {
    await open();
    await reload();
    expect(screen.getByText('Planning...')).toBeInTheDocument();
    expect(said()).toEqual(['Write it']);
    await happens({ type: 'plan', plan: PLAN });
    await happens({ type: 'done' });
    expect(button('Approve Plan')).toBeEnabled();
    expect(screen.getAllByText('Execution Plan')).toHaveLength(1);
  });

  it.each([
    ['a plan', { type: 'plan' as const, plan: PLAN }, 'Awaiting approval'],
    ['a question', ASKS, 'Needs clarification'],
    ['an error', { type: 'error' as const, content: 'No model.' }, 'Error'],
    ['nothing, as it was stopped', { type: 'terminated' as const, message: 'Planning was stopped.' }, 'Stopped'],
  ])('shows what came while it was away: %s', async (_what, event, badge) => {
    await open();
    await happens(event);
    const live = s().messages.map(({ role, content, messageType, questions }) => ({ role, content, messageType, questions }));
    expect(screen.getByText(badge)).toBeInTheDocument();
    await reload();
    expect(screen.getByText(badge)).toBeInTheDocument();
    expect(s().messages.map(({ role, content, messageType, questions }) => ({ role, content, messageType, questions }))).toEqual(live);
    expect(s().running).toBe(false);
  });

  it('shows each step of a plan at work once', async () => {
    await approved();
    await happens({ type: 'step_start', step: 1 });
    await happens({ type: 'step_done', step: 1, result: 'The memo.' });
    await reload();
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(screen.getAllByText('The memo.')).toHaveLength(1);
  });

  it('can answer the question of a step, once', async () => {
    await stepAsks();
    await reload();
    expect(screen.getAllByText('Which city?')).toHaveLength(1);
    await userEvent.type(box(), 'Athens{Enter}');
    expect(planApi.resumeDeepAgentRun.mock.calls[0].slice(3, 6)).toEqual([1, 'Athens', 'So far']);
    await reload();
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(said()).toEqual(['Write it', 'Athens']);
  });

  it('says that it loads', async () => {
    planApi.getDeepAgentConversation.mockReturnValue(new Promise(() => {}));
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    act(() => void s().loadConversation('A'));
    expect(screen.getByText('Loading the plan...')).toHaveAttribute('role', 'status');
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });
});

describe('a connection that is lost', () => {
  it('says so, and does not end the plan', async () => {
    await open();
    await connect('offline');
    expect(screen.getByText('You are offline. The server keeps working on it.')).toBeInTheDocument();
    await connect('reconnecting');
    expect(screen.getByText('Reconnecting… The server keeps working on it.')).toBeInTheDocument();
    await connect('open');
    expect(screen.queryByText(/keeps working/)).not.toBeInTheDocument();
    expect(screen.getByText('Planning...')).toBeInTheDocument();
  });

  it('shows on its return how the plan ended, also when its events are gone', async () => {
    await approved();
    await connect('offline');
    put('assistant', 'All done.', 'execution_done', { run_id: 'run-2', step_count: 1, completed_count: 1 });
    runs.get('run-2')!.status = 'done';
    await connect('open');
    expect(screen.getByText('Complete')).toBeInTheDocument();
    expect(screen.getByText('All done.')).toBeInTheDocument();
  });

  it('asks again when that cannot be read at once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await approved();
    await connect('offline');
    put('assistant', 'All done.', 'execution_done', { run_id: 'run-2', step_count: 1, completed_count: 1 });
    runs.get('run-2')!.status = 'done';
    planApi.getDeepAgentConversation.mockImplementationOnce(lost);
    await connect('open');
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(screen.getByText('All done.')).toBeInTheDocument();
  });

  it('changes nothing on its return while the plan is at work', async () => {
    await approved();
    await connect('offline');
    await connect('open');
    expect(followers.filter((f) => !f.controller.signal.aborted)).toHaveLength(1);
    expect(screen.getByText('Executing...')).toBeInTheDocument();
  });
});

describe('a request whose reply is lost', () => {
  it('that did not arrive gives the text and the files back', async () => {
    planApi.startPlanning.mockImplementation(lost);
    vi.mocked(withdrawRequest).mockResolvedValue({ run_id: null } as never);
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await ask('Write it', { attachments: [FILE] });
    expect(await screen.findByRole('alert')).toHaveTextContent(/nothing was started/);
    expect(box()).toHaveValue('Write it');
    expect(screen.getByText('a.pdf')).toBeInTheDocument();
    expect(said()).toEqual([]);
  });

  it('that arrived is followed', async () => {
    const start = planApi.startPlanning.getMockImplementation()!;
    planApi.startPlanning.mockImplementation(async (...args) => { await start(...args); return lost(); });
    vi.mocked(withdrawRequest).mockResolvedValue({ run_id: 'run-1' } as never);
    await open();
    await happens({ type: 'plan', plan: PLAN });
    expect(button('Approve Plan')).toBeEnabled();
    expect(vi.mocked(withdrawRequest).mock.calls[0][0]).toBe(planApi.startPlanning.mock.calls[0][2]);
  });

  it('lets an approval be given again when it did not arrive', async () => {
    await open();
    await happens({ type: 'plan', plan: PLAN });
    planApi.startDeepAgentRun.mockImplementationOnce(lost);
    vi.mocked(withdrawRequest).mockResolvedValue({ run_id: null } as never);
    await userEvent.click(button('Approve Plan'));
    expect(await screen.findByRole('alert')).toHaveTextContent(/nothing was started/);
    await userEvent.click(button('Approve Plan'));
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says that it checks, and stops the run when the person began anew meanwhile', async () => {
    let answer!: (taken: object) => void;
    planApi.startPlanning.mockImplementation(lost);
    vi.mocked(withdrawRequest).mockReturnValue(new Promise((r) => { answer = r as never; }));
    await open();
    expect(screen.getByText(/Checking whether your message has arrived/)).toBeInTheDocument();
    await userEvent.click(button('New'));
    await act(async () => answer({ run_id: 'run-1' }));
    expect(planApi.terminateDeepAgentRun).toHaveBeenCalledWith('run-1');
    expect(s()).toMatchObject({ planStatus: 'idle', conversationId: null });
  });
});

describe('what the server refuses', () => {
  it('goes back into the box', async () => {
    planApi.startPlanning.mockRejectedValue(refused(503, 'The server is full.'));
    await open();
    expect(screen.getByRole('alert')).toHaveTextContent('The server is full.');
    expect(box()).toHaveValue('Write it');
    expect(said()).toEqual([]);
  });

  it('goes back into the box for changes, with the plan as it was', async () => {
    await open();
    await happens({ type: 'plan', plan: PLAN });
    planApi.startPlanning.mockRejectedValue(refused(503, 'The server is full.'));
    await userEvent.click(button('Request Changes'));
    await userEvent.type(screen.getByRole('textbox'), 'Shorter');
    await userEvent.click(button('Send changes'));
    expect(await screen.findByRole('alert')).toHaveTextContent('The server is full.');
    expect(screen.getByRole('textbox', { name: 'What should be changed?' })).toHaveValue('Shorter');
    expect(button('Approve Plan')).toBeEnabled();
  });

  it('lets a step be answered again', async () => {
    await stepAsks();
    planApi.resumeDeepAgentRun.mockRejectedValueOnce(refused(503, 'The server is full.'));
    await userEvent.type(box(), 'Athens{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('The server is full.');
    expect(box()).toHaveValue('Athens');
    await userEvent.type(box(), '{Enter}');
    expect(planApi.resumeDeepAgentRun).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Executing...')).toBeInTheDocument();
  });

  it('shows the run of the page that was first', async () => {
    await open();
    await happens({ type: 'plan', plan: PLAN });
    await planApi.startDeepAgentRun();
    await userEvent.click(button('Approve Plan'));
    expect(screen.getByRole('alert')).toHaveTextContent('This plan does not wait any more.');
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(followers[followers.length - 1].runId).toBe('run-2');
  });

  it.each([['of the live page', false], ['of a page that was opened later', true]])(
    'hears which run has asked: %s', async (_what, isReloaded) => {
      await stepAsks();
      if (isReloaded) await reload();
      await userEvent.type(box(), 'Athens{Enter}');
      expect(planApi.resumeDeepAgentRun.mock.calls[0][8]).toBe('run-2');
    },
  );

  it('shows the plan as it is now when its question is not open any more, and keeps the text', async () => {
    await stepAsks();
    await planApi.resumeDeepAgentRun(PLAN, 'A', '', 1, 'Paris');
    await userEvent.type(box(), 'Athens{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('This plan does not wait any more.');
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(said()).toEqual(['Write it', 'Paris']);
    // There is no box while the plan is at work. The text is in it afterwards, also when the plan was loaded again.
    await connect('offline');
    put('assistant', 'All done.', 'execution_done', { run_id: 'run-3', step_count: 1, completed_count: 1 });
    runs.get('run-3')!.status = 'done';
    await connect('open');
    expect(box()).toHaveValue('Athens');
  });

  it('begins a new conversation after one that is gone', async () => {
    planApi.startPlanning.mockRejectedValue(refused(404, 'Conversation not found', 'conversation_not_found'));
    await open();
    expect(s().conversationId).toBeNull();
    expect(box()).toHaveValue('Write it');
  });
});

describe('a run', () => {
  it('that has not begun after a while waits for a free place', async () => {
    vi.useFakeTimers();
    await open();
    expect(screen.getByText(/Analyzing your request/)).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(3_100));
    expect(screen.getByText('Waiting for a free place…')).toBeInTheDocument();
    await happens({ type: 'planning' });
    expect(screen.getByText(/Analyzing your request/)).toBeInTheDocument();
  });

  it('can be stopped while the plan is made', async () => {
    await open();
    await userEvent.click(button('Stop'));
    expect(planApi.terminateDeepAgentRun).toHaveBeenCalledWith('run-1');
    await happens({ type: 'terminated', message: 'Planning was stopped.' });
    expect(screen.getByText('Planning was stopped.')).toBeInTheDocument();
    expect(box()).toBeEnabled();
  });

  it('is stopped when the person begins anew', async () => {
    await open();
    await userEvent.click(button('New'));
    expect(planApi.terminateDeepAgentRun).toHaveBeenCalledWith('run-1');
  });

  it('is stopped also when the server cannot be reached at that moment, and nobody is left in doubt', async () => {
    vi.useFakeTimers();
    render(<UnsentStops />);
    await open();
    planApi.terminateDeepAgentRun.mockImplementationOnce(lost).mockImplementationOnce(lost).mockImplementationOnce(lost);
    fireEvent.click(button('New'));
    await act(() => vi.advanceTimersByTimeAsync(2_000));
    expect(screen.getByText(/has not confirmed your stop yet/)).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(planApi.terminateDeepAgentRun).toHaveBeenCalledTimes(4);
    expect(screen.queryByText(/has not confirmed your stop/)).not.toBeInTheDocument();
  });

  it.each([[false, 2], [true, 1]])('a plan that was dismissed without a connection is dismissed later, but not once it is open again: %s', async (opensAgain, times) => {
    vi.useFakeTimers();
    await open();
    await happens({ type: 'plan', plan: PLAN });
    const { conversationId } = s();
    planApi.dismissDeepAgentPlan.mockImplementationOnce(lost);
    fireEvent.click(button('New'));
    if (opensAgain) await act(() => s().loadConversation(conversationId!));
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(planApi.dismissDeepAgentPlan).toHaveBeenCalledTimes(times);
    expect(!!screen.queryByRole('button', { name: 'Approve Plan' })).toBe(opensAgain);
  });
});

it('says what was stored only on the server', async () => {
  await stepAsks();
  expect(stored.rows.map((m) => m.metadata?.type ?? m.message_type)).toEqual(['message', 'plan', 'plan_approved', 'run_id', 'message']);
  expect(localStorage).toHaveLength(0);
});
