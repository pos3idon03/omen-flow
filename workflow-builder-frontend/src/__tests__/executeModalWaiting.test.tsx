import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ExecuteModal from '../components/modals/ExecuteModal';
import { followRun, resumeRun, startRun, terminateRun } from '../api/runs';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn() }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), followRun: vi.fn(), terminateRun: vi.fn(),
}));

type Event = { type: string; [key: string]: unknown };
let send: (event: Event) => void;

const tell = (event: Event) => act(async () => send(event));

async function start() {
  const user = userEvent.setup();
  render(<MemoryRouter><ExecuteModal open workflowId="wf" onClose={vi.fn()} /></MemoryRouter>);
  await user.type(screen.getByLabelText('Message'), 'Go');
  await user.click(screen.getByRole('button', { name: /run/i }));
  return user;
}

describe('ExecuteModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(startRun).mockResolvedValue({ run_id: 'r1', thread_id: 't1', status: 'queued' });
    vi.mocked(resumeRun).mockResolvedValue({ run_id: 'r2', thread_id: 't1', status: 'queued' });
    vi.mocked(followRun).mockImplementation((_id, onEvent) => {
      send = onEvent;
      return new AbortController();
    });
  });

  it('waits for a reviewer and then shows the rest', async () => {
    await start();
    await tell({
      type: 'interrupt', interrupt_prompt: 'Is this fine?', notification_channel: 'slack', resume_run_id: 'r9',
    });
    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Is this fine?')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open approvals/i })).toBeInTheDocument();
    expect(screen.queryByLabelText('Message')).not.toBeInTheDocument();
    expect(vi.mocked(followRun).mock.calls.map((c) => c[0])).toEqual(['r1', 'r9']);

    await tell({ type: 'done', response: 'Finished.' });
    expect(screen.getByText('Finished.')).toBeInTheDocument();
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
  });

  it('lets the person answer a question that is asked in the chat', async () => {
    const user = await start();
    await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat' });
    expect(screen.getByText('Which year?')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Your answer'), '2026');
    await user.click(screen.getByRole('button', { name: /answer/i }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 't1', '2026', undefined);
    expect(vi.mocked(followRun).mock.calls.at(-1)![0]).toBe('r2');
  });

  it('leaves the answer mode when no question waits', async () => {
    const user = await start();
    await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat' });
    vi.mocked(resumeRun).mockRejectedValue(
      new Error('There is no question waiting for an answer. Send a new message to continue.'),
    );
    await user.type(screen.getByLabelText('Your answer'), '2026');
    await user.click(screen.getByRole('button', { name: /answer/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('There is no question waiting');
    expect(screen.getByLabelText('Message')).toHaveValue('2026');
  });

  it('stays in the answer mode after another refusal', async () => {
    const user = await start();
    await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat' });
    vi.mocked(resumeRun).mockRejectedValue(new Error('This conversation is busy.'));
    await user.type(screen.getByLabelText('Your answer'), '2026');
    await user.click(screen.getByRole('button', { name: /answer/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This conversation is busy.');
    expect(screen.getByLabelText('Your answer')).toHaveValue('2026');
  });

  it('shows an error event', async () => {
    await start();
    await tell({ type: 'error', message: 'The model is not reachable.' });
    expect(screen.getByRole('alert')).toHaveTextContent('The model is not reachable.');
    expect(screen.getByRole('button', { name: /run/i })).toBeInTheDocument();
  });

  describe('Stop', () => {
    it('says why nothing was stopped, and goes on showing the run', async () => {
      const user = await start();
      vi.mocked(terminateRun).mockResolvedValue({ terminated: false, message: 'Run already finished' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Run already finished');
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();

      await tell({ type: 'done', response: 'Finished.' });
      expect(screen.getByText('Finished.')).toBeInTheDocument();
    });

    it('believes the last event, also when that is a question', async () => {
      const user = await start();
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, message: 'Cancellation requested.' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();
      await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat' });
      expect(screen.getByLabelText('Your answer')).toBeInTheDocument();
    });

    it('shows that the run was stopped', async () => {
      const user = await start();
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, message: 'Terminated' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      await tell({ type: 'terminated', message: 'Please check the action.' });
      expect(screen.getByText('[stopped]')).toBeInTheDocument();
      expect(screen.getByText('Please check the action.')).toBeInTheDocument();
    });

    it('follows on while the stop of a waiting question is only requested', async () => {
      const user = await start();
      await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, message: 'Cancellation requested.' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(await screen.findByText('Cancellation requested.')).toBeInTheDocument();
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });

    it('ends the question that waits for a reviewer', async () => {
      const user = await start();
      await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, message: 'Terminated' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(terminateRun).toHaveBeenCalledWith('r9');
      expect(await screen.findByText('[stopped]')).toBeInTheDocument();
      expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
    });
  });
});
