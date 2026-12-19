import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as api from '../api/deepAgent';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { happens, planOf, put, refused, restart, stored } from './planServer';

vi.mock('../api/deepAgent', async () => (await import('./planServer')).planApi);
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const s = () => useDeepAgentStore.getState();
const approve = () => screen.queryByRole('button', { name: 'Approve Plan' });

beforeEach(() => {
  restart();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
});

async function makePlan(text = 'Write it') {
  await act(async () => void (await s().sendMessage(text, { origin: 'free_planning' })));
  await happens({ type: 'plan', plan: planOf(text) });
  await happens({ type: 'done' });
}

async function reload() {
  act(() => useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true));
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
    expect(api.startDeepAgentRun).toHaveBeenCalledWith(planOf('Write it'), 'A', 'Write it', 'free_planning', expect.any(String));
    expect(screen.getByText('Executing...')).toBeInTheDocument();
  });

  it('keeps the first request when changes were asked for', async () => {
    await open();
    await act(async () => s().rejectPlan('Shorter'));
    await happens({ type: 'plan', plan: planOf('Short') });
    await reload();
    await userEvent.click(approve()!);
    expect(api.startDeepAgentRun).toHaveBeenCalledWith(planOf('Short'), 'A', 'Write it', 'free_planning', expect.any(String));
  });

  it('can be approved when only an older plan has ended, also after it was made', async () => {
    await open();
    await userEvent.click(approve()!);
    await happens({ type: 'done', summary: 'All done.', step_count: 1, completed_count: 1 });
    await reload();
    expect(approve()).not.toBeInTheDocument();
    await makePlan('A poem');
    put('system', 'Execution failed: x', 'execution_done', { run_id: 'run-2', error: true });
    stored.status = 'failed';
    await reload();
    expect(screen.getAllByRole('button', { name: 'Approve Plan' })).toHaveLength(1);
    expect(api.getDeepAgentRunStatus).not.toHaveBeenCalled();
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

  it('when nobody has said whether its run has begun', async () => {
    await open();
    stored.rows[1].metadata!.taken_by = 'run-9';
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.getByText('Not known')).toBeInTheDocument();
    put('system', 'run-9', 'message', { type: 'run_id', run_id: 'run-9' });
    put('assistant', 'All done.', 'execution_done', { run_id: 'run-9', step_count: 1, completed_count: 1 });
    await userEvent.click(screen.getByRole('button', { name: 'Check again' }));
    expect(screen.getByText('Complete')).toBeInTheDocument();
  });

  it('when it has ended or was stopped', async () => {
    await open();
    await userEvent.click(approve()!);
    await happens({ type: 'terminated', message: 'Run was cancelled by user.' });
    stored.status = 'failed';
    await reload();
    expect(approve()).not.toBeInTheDocument();
    expect(screen.getByText('Stopped')).toBeInTheDocument();
  });

  it('when changes were asked for, and no newer plan came', async () => {
    await open();
    await act(async () => s().rejectPlan('Shorter'));
    await happens({ type: 'error', content: 'No model.' });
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
    put('user', 'Old');
    put('assistant', JSON.stringify(planOf('Old')), 'plan');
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
    await happens({ type: 'done', summary: 'All done.' });
    expect(screen.queryByText(/Plan 1/)).not.toBeInTheDocument();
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
    put('assistant', 'All done.', 'execution_done', { run_id: 'run-of-nobody' });
    await reload();
    expect(screen.getByText('All done.')).toBeInTheDocument();
    expect(screen.queryByText(/^Plan \d:/)).not.toBeInTheDocument();
  });
});

describe('a plan that the server refuses', () => {
  it('says why, and waits as before, also after a reload', async () => {
    vi.mocked(api.startDeepAgentRun).mockRejectedValue(refused(403, 'You may not use this agent.'));
    await open();
    await userEvent.click(approve()!);
    expect(screen.getByRole('alert')).toHaveTextContent('You may not use this agent.');
    expect(approve()).toBeEnabled();
    await reload();
    expect(approve()).toBeEnabled();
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
    stored.status = 'completed';
    await reload();
    expect(s()).toMatchObject({ planStatus: 'done', runId: null, running: false });
  });
});
