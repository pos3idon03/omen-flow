import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { followRun } from '../api/runs';
import { terminateThread } from '../api/execution';
import type { AgentChatEvent } from '../types/agent';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/runs', () => ({ followRun: vi.fn() }));
vi.mock('../api/agents', () => ({
  streamAgentChat: vi.fn(),
  resumeAgentChat: vi.fn(),
  getChatHistory: vi.fn().mockResolvedValue({ thread_id: 't', messages: [] }),
}));

type Send = (event: AgentChatEvent) => void;
let chat: Send;
let chatEnds: () => void;
let chatFails: (err: Error) => void;
let follow: Send;
let followed: AbortController;

const QUESTION = {
  interrupted: true,
  interrupt_type: 'guard',
  tool_name: 'send_memo',
  tool_display_name: 'Send memo',
  tool_args: { to: 'board' },
  notification_channel: 'approvals_page',
  resume_run_id: 'run-after',
} as const;

const asks = (send: Send, over: Partial<AgentChatEvent> = {}) =>
  act(async () => {
    send({ type: 'guard_pending', ...QUESTION, ...over });
    send({ type: 'interrupt', ...QUESTION, ...over });
  });

async function start() {
  const user = userEvent.setup();
  render(<MemoryRouter><AgentChatPanel agentId="a1" /></MemoryRouter>);
  await user.type(screen.getByPlaceholderText('Type a message...'), 'Write it');
  await user.click(screen.getByRole('button', { name: /send/i }));
  await act(async () => chat({ type: 'thread_id', thread_id: 'thread-1' }));
  return user;
}

async function startAndWait() {
  const user = await start();
  await asks((e) => chat(e));
  await act(async () => chatEnds());
  return user;
}

describe('AgentChatPanel with a reviewer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(streamAgentChat).mockImplementation((_a, _m, _t, _f, onEvent, onError, onDone) => {
      [chat, chatFails, chatEnds] = [onEvent, onError, onDone];
      return new AbortController();
    });
    vi.mocked(resumeAgentChat).mockImplementation((_a, _t, _d, _f, onEvent, onError, onDone) => {
      [chat, chatFails, chatEnds] = [onEvent, onError, onDone];
      return new AbortController();
    });
    vi.mocked(followRun).mockImplementation((_id, onEvent) => {
      const ctrl = new AbortController();
      followed = ctrl;
      // Like the real one: nothing arrives once it is aborted.
      follow = (event) => void (ctrl.signal.aborted || onEvent(event as never));
      return ctrl;
    });
  });

  it.each(['approvals_page', 'slack'])('waits for the reviewer when it asks through %s', async (channel) => {
    await start();
    await asks((e) => chat(e), { notification_channel: channel });
    await act(async () => chatEnds());

    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Send memo')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open approvals/i })).toHaveAttribute('href', '/approvals');
    expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /reject/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(followRun).toHaveBeenCalledTimes(1);
    expect(vi.mocked(followRun).mock.calls[0][0]).toBe('run-after');
  });

  it('shows the rest after the answer', async () => {
    await startAndWait();
    await act(async () => follow({ type: 'chunk', content: 'Memo ' }));
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();

    await act(async () => follow({ type: 'done', response: 'Memo sent.' }));
    expect(screen.getByText('Memo sent.')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Type a message...')).toBeEnabled();
  });

  it('waits again when the agent asks another question', async () => {
    await startAndWait();
    await act(async () => follow({ type: 'chunk', content: 'One more.' }));
    const same = follow;
    await asks((e) => same(e), { resume_run_id: 'run-third', tool_display_name: 'Send report' });

    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Send report')).toBeInTheDocument();
    expect(vi.mocked(followRun).mock.calls.map((c) => c[0])).toEqual(['run-after', 'run-third']);
    expect(screen.queryByText('Reasoning...')).not.toBeInTheDocument();
  });

  it('shows why it could not go on', async () => {
    await startAndWait();
    await act(async () => follow({ type: 'error', message: 'This approval is out of date.' }));
    expect(screen.getByRole('alert')).toHaveTextContent('This approval is out of date.');
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
  });

  it('stops following in a new chat', async () => {
    const user = await startAndWait();
    await user.click(screen.getByTitle('Start new chat'));
    expect(followed.signal.aborted).toBe(true);
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
  });

  describe('Stop', () => {
    it('believes the stream, not the reply', async () => {
      const user = await start();
      vi.mocked(terminateThread).mockResolvedValue({ terminated: true, thread_id: 'thread-1', message: 'x' });
      await user.click(screen.getByRole('button', { name: 'Stop' }));

      expect(terminateThread).toHaveBeenCalledWith('thread-1');
      expect(screen.queryByText('This was stopped.')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();

      await act(async () => {
        chat({ type: 'terminated', message: 'This was stopped.' });
        chatEnds();
      });
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
    });

    it('shows the question when the run ends with one', async () => {
      const user = await start();
      vi.mocked(terminateThread).mockResolvedValue({ terminated: true, thread_id: 'thread-1', message: 'x' });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await asks((e) => chat(e));
      await act(async () => chatEnds());
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });

    it('says why nothing was stopped', async () => {
      const user = await start();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: false, thread_id: 'thread-1', message: 'This run is over, so there was nothing to stop.',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('there was nothing to stop');
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('ends the question that waits for a reviewer', async () => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockResolvedValue({ terminated: true, thread_id: 'thread-1', message: 'Terminated' });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await waitFor(() => expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument());
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
      expect(followed.signal.aborted).toBe(true);
    });

    it('follows on while the stop is only requested', async () => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: true, thread_id: 'thread-1', message: 'Cancellation requested.',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(await screen.findByText('Cancellation requested.')).toBeInTheDocument();
      expect(screen.queryByText('This was stopped.')).not.toBeInTheDocument();
      expect(followed.signal.aborted).toBe(false);
      await act(async () => follow({ type: 'done', response: 'Memo sent.' }));
      expect(screen.getByText('Memo sent.')).toBeInTheDocument();
    });

    it('keeps following a run that went on before the stop was answered', async () => {
      const user = await startAndWait();
      let reply!: (value: Awaited<ReturnType<typeof terminateThread>>) => void;
      vi.mocked(terminateThread).mockReturnValue(new Promise((r) => { reply = r; }));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await act(async () => follow({ type: 'chunk', content: 'Memo' }));
      await act(async () => reply({ terminated: true, thread_id: 'thread-1', message: 'Terminated' }));
      expect(screen.queryByText('This was stopped.')).not.toBeInTheDocument();
      await act(async () => follow({ type: 'terminated', message: 'This was stopped.' }));
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
    });

    it('keeps waiting when the question could not be ended', async () => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockRejectedValue(new Error('Service Unavailable'));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Service Unavailable');
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });
  });

  describe('a question in the chat', () => {
    const NONE = 'There is no question waiting for an answer. Send a new message to continue.';

    async function answerInChat() {
      const user = await start();
      await asks((e) => chat(e), { notification_channel: 'chat', resume_run_id: undefined });
      await act(async () => chatEnds());
      await user.click(screen.getByRole('button', { name: 'Approve' }));
    }

    it('is left when no question waits any more', async () => {
      await answerInChat();
      await act(async () => {
        chat({ type: 'error', message: NONE });
        chatEnds();
      });
      expect(screen.getByRole('alert')).toHaveTextContent(NONE);
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      expect(screen.getByPlaceholderText('Type a message...')).toBeEnabled();
    });

    it('comes back when the answer was not passed on', async () => {
      await answerInChat();
      await act(async () => chatFails(new Error('Your answer could not be passed on. Please try again.')));
      expect(screen.getByRole('alert')).toHaveTextContent('could not be passed on');
      expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
    });
  });
});
