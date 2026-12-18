import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as api from '../api/deepAgent';
import type { DeepAgentMessage, DeepAgentSSEEvent } from '../api/deepAgent';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useDeepAgentStore } from '../stores/deepAgentStore';

vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), startDeepAgentRun: vi.fn(), resumeDeepAgentRun: vi.fn(), subscribeDeepAgentRunEvents: vi.fn(),
  getDeepAgentRunStatus: vi.fn(), terminateDeepAgentRun: vi.fn(), createDeepAgentConversation: vi.fn(),
  saveDeepAgentMessage: vi.fn(), getDeepAgentConversation: vi.fn(),
}));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const planOf = (text: string) => ({
  reasoning: text, steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: text, expected_input: '' }],
});
const s = () => useDeepAgentStore.getState();
const approve = () => screen.queryByRole('button', { name: 'Approve Plan' });

/** What the server has stored. */
let stored: DeepAgentMessage[];
let status: string;
let planner: (event: DeepAgentSSEEvent) => void;
/** Saves that fail, by what is saved. */
let failing: (m: Partial<DeepAgentMessage>) => boolean;

async function put(role: string, content: string, message_type = 'message', metadata?: Record<string, unknown>) {
  const message = {
    id: `m${stored.length}`, conversation_id: 'A', role, content, message_type, metadata, created_at: new Date().toISOString(),
  };
  if (failing(message)) throw new Error('offline');
  stored.push(message);
  return message;
}

beforeEach(() => {
  vi.clearAllMocks();
  [stored, status, failing] = [[], 'planning', () => false];
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  vi.mocked(api.createDeepAgentConversation).mockResolvedValue({ id: 'A' } as never);
  vi.mocked(api.saveDeepAgentMessage).mockImplementation((_id, ...message) => put(...message));
  vi.mocked(api.getDeepAgentConversation).mockImplementation(async () => ({
    id: 'A', title: 'A', status, messages: JSON.parse(JSON.stringify(stored)),
  }));
  vi.mocked(api.streamDeepAgentPlan).mockImplementation((_i, _h, onEvent) => {
    planner = onEvent;
    return new AbortController();
  });
  vi.mocked(api.startDeepAgentRun).mockResolvedValue({ run_id: 'run-1', status: 'queued' });
  vi.mocked(api.subscribeDeepAgentRunEvents).mockReturnValue(new AbortController());
  vi.mocked(api.getDeepAgentRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'running' });
});

async function makePlan(text = 'Write it') {
  await act(async () => void (await s().sendMessage(text, { origin: 'free_planning' })));
  await act(async () => {
    planner({ type: 'plan', plan: planOf(text) });
    planner({ type: 'done' });
  });
}

async function reload() {
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  await act(() => s().loadConversation('A'));
}

async function open() {
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  await makePlan();
}

describe('a plan that awaits approval', () => {
  it('can be approved after a reload, as before it', async () => {
    await open();
    await reload();
    expect(screen.getByText('Awaiting approval')).toBeInTheDocument();
    await userEvent.click(approve()!);
    expect(api.startDeepAgentRun).toHaveBeenCalledTimes(1);
    expect(api.startDeepAgentRun).toHaveBeenCalledWith(planOf('Write it'), 'A', 'Write it', 'free_planning');
    expect(screen.getByText('Executing...')).toBeInTheDocument();
  });

  it('keeps the first request when changes were asked for', async () => {
    await open();
    await act(async () => s().rejectPlan('Shorter'));
    await act(async () => planner({ type: 'plan', plan: planOf('Short') }));
    await reload();
    await userEvent.click(approve()!);
    expect(api.startDeepAgentRun).toHaveBeenCalledWith(planOf('Short'), 'A', 'Write it', 'free_planning');
  });

  it('can be approved when only an older plan has ended, also after it was made', async () => {
    await open();
    await userEvent.click(approve()!);
    await put('assistant', 'All done.', 'execution_done', { run_id: 'run-1', step_count: 1, completed_count: 1 });
    await reload();
    expect(approve()).not.toBeInTheDocument();
    await makePlan('A poem');
    await put('system', 'Execution failed: x', 'execution_done', { run_id: 'run-1', error: true });
    status = 'failed';
    await reload();
    expect(screen.getAllByRole('button', { name: 'Approve Plan' })).toHaveLength(1);
    expect(api.getDeepAgentRunStatus).not.toHaveBeenCalled();
  });

  it('is not approved twice from two pages', async () => {
    await open();
    await put('system', 'Plan approved.', 'message', { type: 'plan_approved' });
    await put('system', 'run-2', 'message', { type: 'run_id', run_id: 'run-2' });
    await userEvent.click(approve()!);
    expect(api.startDeepAgentRun).not.toHaveBeenCalled();
    expect(screen.getByText('Executing...')).toBeInTheDocument();
    expect(vi.mocked(api.subscribeDeepAgentRunEvents).mock.calls[0][0]).toBe('run-2');
  });

  it.each([
    ['saved', () => { failing = (m) => m.metadata?.type === 'plan_approved'; }],
    ['checked', () => vi.mocked(api.getDeepAgentConversation).mockRejectedValueOnce(new Error('offline'))],
  ])('is not started when the approval cannot be %s, and can be approved again', async (_what, given) => {
    await open();
    given();
    await userEvent.click(approve()!);
    expect(screen.getByRole('alert')).toHaveTextContent(/Nothing was started/);
    expect(api.startDeepAgentRun).not.toHaveBeenCalled();
    failing = () => false;
    await userEvent.click(approve()!);
    expect(api.startDeepAgentRun).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('is saved again when that has failed before', async () => {
    failing = (m) => m.message_type === 'plan';
    await open();
    failing = () => false;
    await userEvent.click(approve()!);
    expect(stored.map((m) => m.metadata?.type ?? m.message_type)).toEqual(['message', 'plan', 'plan_approved', 'run_id']);
    expect(api.startDeepAgentRun).toHaveBeenCalledTimes(1);
  });
});

describe('a plan cannot be approved after a reload', () => {
  it('when it runs', async () => {
    await open();
    await userEvent.click(approve()!);
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.getByText('Executing...')).toBeInTheDocument();
  });

  it.each([
    ['was lost', () => vi.mocked(api.startDeepAgentRun).mockRejectedValue(Object.assign(new Error('x'), { code: 'ERR_NETWORK' }))],
    ['could not be saved', () => { failing = (m) => m.metadata?.type === 'run_id'; }],
  ])('when it was approved, but its run %s', async (_what, given) => {
    await open();
    given();
    await userEvent.click(approve()!);
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.getByText('Not known')).toBeInTheDocument();
    await put('assistant', 'All done.', 'execution_done', { run_id: 'run-9', step_count: 1, completed_count: 1 });
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(screen.getByText('Complete')).toBeInTheDocument();
  });

  it('when it has ended or was stopped', async () => {
    await open();
    await userEvent.click(approve()!);
    await put('system', 'Run was cancelled by user.', 'execution_done', { run_id: 'run-1' });
    status = 'failed';
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.getByText('Stopped')).toBeInTheDocument();
  });

  it('when changes were asked for, and no newer plan came', async () => {
    await open();
    await act(async () => s().rejectPlan('Shorter'));
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Message' })).toBeInTheDocument();
  });

  it('when the person began anew', async () => {
    await open();
    await userEvent.click(screen.getByRole('button', { name: 'New' }));
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.queryByText(/not known/)).not.toBeInTheDocument();
  });

  it('when it was made before approvals were saved', async () => {
    await put('user', 'Old');
    await put('assistant', JSON.stringify(planOf('Old')), 'plan');
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await reload();
    expect(approve()).not.toBeInTheDocument();
  });
});

it('shows nothing of the notes that are only for the page', async () => {
  await open();
  await userEvent.click(approve()!);
  await reload();
  expect(screen.queryByText(/Plan approved|run-1/)).not.toBeInTheDocument();
});

it('says that a plan which was deleted does not exist', async () => {
  vi.mocked(api.getDeepAgentConversation).mockRejectedValue(Object.assign(new Error('Conversation not found'), { status: 404 }));
  render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
  await reload();
  expect(screen.getByRole('alert')).toHaveTextContent('This plan does not exist any more.');
  expect(s().conversationId).toBeNull();
});

describe('the end of a plan', () => {
  it('names its plan when there are several, live and after a reload', async () => {
    await open();
    await userEvent.click(approve()!);
    await act(async () => vi.mocked(api.subscribeDeepAgentRunEvents).mock.calls[0][1]({ type: 'done', summary: 'All done.' }));
    expect(screen.queryByText(/Plan 1/)).not.toBeInTheDocument();
    await put('assistant', 'All done.', 'execution_done', { run_id: 'run-1' });
    await makePlan('A poem');
    for (const load of [async () => {}, reload]) {
      await load();
      expect(screen.getByText('Execution Plan 1')).toBeInTheDocument();
      expect(screen.getByText('Execution Plan 2')).toBeInTheDocument();
      expect(screen.getByText('Plan 1:')).toBeInTheDocument();
    }
  });

  it('does not name a plan when it is not known which', async () => {
    await open();
    await userEvent.click(approve()!);
    await makePlan('A poem');
    await put('assistant', 'All done.', 'execution_done', { run_id: 'run-of-nobody' });
    await reload();
    expect(screen.getByText('All done.')).toBeInTheDocument();
    expect(screen.queryByText(/^Plan \d:/)).not.toBeInTheDocument();
  });
});

describe('a plan that the server refuses', () => {
  const refused = (status: number, message: string) => Object.assign(new Error(message), { status });

  it('says why nothing was started, also after a reload, and takes another request', async () => {
    vi.mocked(api.startDeepAgentRun).mockRejectedValue(refused(403, 'You may not use this agent.'));
    await open();
    await userEvent.click(approve()!);
    expect(screen.getByRole('alert')).toHaveTextContent('You may not use this agent. Nothing was started. You can ask for another plan.');
    expect(screen.getByRole('textbox', { name: 'Message' })).toBeEnabled();
    await reload();
    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(screen.getByText(/You may not use this agent\. Nothing was started/)).toBeInTheDocument();
  });

  it('can be loaded again after a 503', async () => {
    await open();
    vi.mocked(api.getDeepAgentConversation).mockRejectedValueOnce(refused(503, 'This cannot be opened right now.'));
    await reload();
    expect(screen.getByRole('alert')).toHaveTextContent('This cannot be opened right now.');
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(screen.getByText('Awaiting approval')).toBeInTheDocument();
  });

  it('does not wait for a run that the server does not know', async () => {
    await open();
    await userEvent.click(approve()!);
    vi.mocked(api.getDeepAgentRunStatus).mockRejectedValue(refused(404, 'Run not found'));
    status = 'completed';
    await reload();
    expect(s()).toMatchObject({ planStatus: 'done', runId: null, running: false });
  });
});
