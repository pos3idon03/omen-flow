import { StrictMode, useState } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import { getChatHistory, resumeAgentChat, streamAgentChat } from '../api/agents';
import { followRun, getRunStatus } from '../api/runs';
import { terminateThread } from '../api/execution';
import { listApprovals } from '../api/approvals';
import {
  approvalRow, failureEvent, guardEvent, notShownError, notShownEvent, openQuestion, PARTLY_DONE, reviewerWaitsError,
  reviewerWaitsEvent, RUN_OF_ROW,
} from './approvalRow';
import type { AgentChatEvent } from '../types/agent';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn() }));
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn() }));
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
  ...guardEvent({ to: 'board' }), notification_channel: 'approvals_page', resume_run_id: 'run-after',
};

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
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [], done: [] });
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

  it('is free again when a new chat begins while the run goes on after the answer', async () => {
    const user = await startAndWait();
    await act(async () => follow({ type: 'chunk', content: 'Going on' }));
    expect(screen.getByRole('button', { name: 'Stop' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /new chat/i }));
    expect(followed.signal.aborted).toBe(true);
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
  });

  it.each(['approvals_page', 'slack'])('waits for the reviewer when it asks through %s', async (channel) => {
    await start();
    await asks((e) => chat(e), { notification_channel: channel });
    await act(async () => chatEnds());

    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Send Memo')).toBeInTheDocument();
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
    await asks((e) => same(e), { resume_run_id: 'run-third', approval_metadata: { ...QUESTION.approval_metadata, tool_display_name: 'Send report' } });

    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByText('Send report')).toBeInTheDocument();
    expect(vi.mocked(followRun).mock.calls.map((c) => c[0])).toEqual(['run-after', 'run-third']);
    expect(screen.queryByText('Thinking…')).not.toBeInTheDocument();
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

  it('shows why the question was closed', async () => {
    await startAndWait();
    await act(async () => follow({ type: 'terminated', message: 'The plan has ended.' }));
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
    expect(screen.getByText('The plan has ended.')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Type a message...')).toHaveFocus();
  });

  it('learns from the list of approvals that the question was replaced', async () => {
    const metadata = { ...approvalRow().metadata, closed_by: 'new_pause' };
    vi.mocked(listApprovals).mockResolvedValue({
      to_give: [], to_receive: [], done: [approvalRow({ status: 'superseded', metadata })],
    });
    await start();
    await asks((e) => chat(e), { resume_run_id: RUN_OF_ROW });
    expect(await screen.findByText(/question was replaced/)).toBeInTheDocument();
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
  });

  it('can be left when nobody knows the question', async () => {
    const user = await startAndWait();
    await user.click(await screen.findByRole('button', { name: 'Leave' }));
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
    expect(followed.signal.aborted).toBe(true);
    expect(terminateThread).not.toHaveBeenCalled();
  });

  it('says that the rest is gone when it was answered long ago, and can be left', async () => {
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'pending' });
    vi.mocked(listApprovals).mockResolvedValue({
      to_give: [], to_receive: [], done: [approvalRow({ status: 'approved', resolved_at: '2026-12-01T11:00:00Z' })],
    });
    const user = await start();
    await asks((e) => chat(e), { resume_run_id: RUN_OF_ROW });
    await act(async () => chatEnds());
    expect(await screen.findByRole('group', { name: 'A reviewer has answered' })).toHaveTextContent('cannot be shown here any more');
    expect(screen.queryByRole('button', { name: /stop/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(screen.getByText(/^A reviewer has answered this\./)).toBeInTheDocument();
    expect(screen.queryByText(/can still answer/)).not.toBeInTheDocument();
    expect(followed.signal.aborted).toBe(true);
    expect(screen.getByPlaceholderText('Type a message...')).toBeEnabled();
  });

  it('offers no way out while the question is in the list', async () => {
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [approvalRow()], done: [] });
    await start();
    await asks((e) => chat(e), { resume_run_id: RUN_OF_ROW });
    expect(screen.queryByRole('button', { name: 'Leave' })).not.toBeInTheDocument();
  });

  it('moves the focus to the waiting card when the message box goes', async () => {
    await startAndWait();
    expect(screen.getByRole('group', { name: 'Waiting for a reviewer' })).toHaveFocus();
  });

  it('shows the arguments exactly, and a long one in full on request', async () => {
    const user = await start();
    const link = '[10 EUR](https://pay.example/?amount=99999)';
    const long = `${'x'.repeat(250)} end`;
    await asks((e) => chat(e), { ...guardEvent({ link, long, name: 'a\u202Eb' }), notification_channel: 'slack' });
    expect(screen.getByText(link)).toBeInTheDocument();
    expect(screen.getByText('[U+202E]')).toBeInTheDocument();
    expect(screen.queryByText(long)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Show all of long' }));
    expect(screen.getByText(long)).toBeInTheDocument();
  });

  it('shows the warning of an action that is asked again, and follows its new run', async () => {
    await startAndWait();
    const metadata = { ...QUESTION.approval_metadata, note: PARTLY_DONE };
    const same = follow;
    await act(async () => same({
      ...QUESTION, type: 'interrupt', interrupt_id: 'i2', resume_run_id: 'run-again', approval_metadata: metadata,
    }));
    expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    expect(screen.getByRole('note', { name: 'Warning' })).toHaveTextContent(PARTLY_DONE);
    expect(vi.mocked(followRun).mock.calls.map((c) => c[0])).toEqual(['run-after', 'run-again']);
    await act(async () => follow({ type: 'done', response: 'Memo sent.' }));
    expect(screen.getByText('Memo sent.')).toBeInTheDocument();
  });

  it('says what is asked when a tool keeps failing', async () => {
    await start();
    await act(async () => {
      chat({ ...failureEvent, type: 'guard_pending', resume_run_id: 'run-after' });
      chat({ ...failureEvent, type: 'interrupt', resume_run_id: 'run-after' });
    });
    const card = screen.getByRole('group', { name: 'Waiting for a reviewer' });
    expect(card).toHaveTextContent('The tool create_note keeps failing. Should the agent try it again, or go on without it?');
    expect(card).toHaveTextContent('Error: 401');
    expect(card).not.toHaveTextContent('wants to');
    expect(card.querySelector('a[href*=evil]')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });

  describe('Stop', () => {
    it.each([['thread-other'], [null]])('goes to the run on the screen after %s is selected', async (selected) => {
      const user = userEvent.setup();
      const panel = (id: string | null) => (
        <MemoryRouter><AgentChatPanel agentId="a1" selectedThreadId={id} /></MemoryRouter>
      );
      const { rerender } = render(panel('thread-0'));
      await act(async () => {});
      await user.type(screen.getByPlaceholderText('Type a message...'), 'Write it');
      await user.click(screen.getByRole('button', { name: /send/i }));
      await act(async () => chat({ type: 'thread_id', thread_id: 'thread-0' }));
      rerender(panel(selected));
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: true, thread_id: 'thread-0', outcome: 'not_yet', message: 'Cancellation requested.',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(vi.mocked(terminateThread).mock.calls).toEqual([['thread-0']]);
    });

    it('stops nothing else when the run on the screen has no thread yet', async () => {
      const user = userEvent.setup();
      const controller = new AbortController();
      vi.mocked(streamAgentChat).mockReturnValue(controller);
      const panel = (id: string | null) => (
        <MemoryRouter><AgentChatPanel agentId="a1" selectedThreadId={id} /></MemoryRouter>
      );
      const { rerender } = render(panel(null));
      await user.type(screen.getByPlaceholderText('Type a message...'), 'Write it');
      await user.click(screen.getByRole('button', { name: /send/i }));
      rerender(panel('thread-other'));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(terminateThread).not.toHaveBeenCalled();
      expect(controller.signal.aborted).toBe(true);
    });

    it('believes the stream, not the reply', async () => {
      const user = await start();
      vi.mocked(terminateThread).mockResolvedValue({ terminated: true, thread_id: 'thread-1', outcome: 'not_yet', message: 'x' });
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
      vi.mocked(terminateThread).mockResolvedValue({ terminated: true, thread_id: 'thread-1', outcome: 'not_yet', message: 'x' });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await asks((e) => chat(e));
      await act(async () => chatEnds());
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });

    it('says why nothing was stopped', async () => {
      const user = await start();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: false, thread_id: 'thread-1', outcome: 'over', message: 'This run is over, so there was nothing to stop.',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('there was nothing to stop');
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('ends the question that waits for a reviewer', async () => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockResolvedValue({ terminated: true, thread_id: 'thread-1', outcome: 'ended', message: 'Terminated' });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await waitFor(() => expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument());
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
      expect(followed.signal.aborted).toBe(true);
    });

    it('follows on while the stop is only requested', async () => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: true, thread_id: 'thread-1', outcome: 'not_yet', message: 'Cancellation requested.',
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
      await act(async () => reply({ terminated: true, thread_id: 'thread-1', outcome: 'ended', message: 'Terminated' }));
      expect(screen.queryByText('This was stopped.')).not.toBeInTheDocument();
      await act(async () => follow({ type: 'terminated', message: 'This was stopped.' }));
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
    });

    it.each(['over', 'unknown'] as const)('leaves the question when the answer is %s', async (outcome) => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: false, thread_id: 'thread-1', outcome, message: 'Nothing was left to stop.',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Nothing was left to stop.');
      expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
      expect(screen.queryByText('This was stopped.')).not.toBeInTheDocument();
      expect(followed.signal.aborted).toBe(true);
    });

    it.each(['reply first', 'event first'])('lets the next run be stopped: %s', async (order) => {
      const user = await startAndWait();
      let answer!: (value: Awaited<ReturnType<typeof terminateThread>>) => void;
      vi.mocked(terminateThread).mockReturnValue(new Promise((r) => { answer = r; }));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      const reply = () => act(async () => answer({
        terminated: true, thread_id: 'thread-1', outcome: 'ended', message: 'Terminated',
      }));
      const event = () => act(async () => follow({ type: 'terminated', message: 'This was stopped.' }));
      if (order === 'reply first') { await reply(); await event(); } else { await event(); await reply(); }
      expect(screen.getAllByText('This was stopped.')).toHaveLength(1);

      await user.type(screen.getByPlaceholderText('Type a message...'), 'Again');
      await user.click(screen.getByRole('button', { name: /send/i }));
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('does not mix a late reply into the next run', async () => {
      const user = await startAndWait();
      let answer!: (value: Awaited<ReturnType<typeof terminateThread>>) => void;
      vi.mocked(terminateThread).mockReturnValue(new Promise((r) => { answer = r; }));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await act(async () => follow({ type: 'terminated', message: 'This was stopped.' }));
      await user.type(screen.getByPlaceholderText('Type a message...'), 'Again');
      await user.click(screen.getByRole('button', { name: /send/i }));
      await asks((e) => chat(e), { resume_run_id: 'run-next' });
      await act(async () => answer({
        terminated: true, thread_id: 'thread-1', outcome: 'ended', message: 'Terminated',
      }));
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });

    it('keeps waiting when the question could not be ended', async () => {
      const user = await startAndWait();
      vi.mocked(terminateThread).mockRejectedValue(new Error('Service Unavailable'));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Service Unavailable');
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });
  });

  describe('an answer to another question than the open one', () => {
    const OPEN = openQuestion({ to: 'the press' });
    const box = () => screen.getByPlaceholderText('Type a message...');
    const refuse = (question?: object) => act(async () => {
      chat({ type: 'thread_id', thread_id: 'thread-1' });
      chat(notShownEvent(question) as AgentChatEvent);
      chatEnds();
    });

    async function typeYesAfterReload(text = 'yes') {
      const user = userEvent.setup();
      render(<MemoryRouter><AgentChatPanel agentId="a1" selectedThreadId="thread-1" /></MemoryRouter>);
      await waitFor(() => expect(box()).toBeEnabled());
      await user.type(box(), text);
      await user.click(screen.getByRole('button', { name: /send/i }));
      return user;
    }

    it('shows the question after a reload, and approves nothing until it is clicked', async () => {
      const user = await typeYesAfterReload();
      expect(vi.mocked(streamAgentChat).mock.calls[0].slice(0, 3)).toEqual(['a1', 'yes', 'thread-1']);
      await refuse(OPEN);

      expect(screen.getByRole('group', { name: 'Tool Approval Required' })).toHaveTextContent('the press');
      expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
      expect(streamAgentChat).toHaveBeenCalledTimes(1);
      expect(resumeAgentChat).not.toHaveBeenCalled();
      // It was not stored, and it would not be an answer to anything later.
      expect(screen.queryByText('yes')).not.toBeInTheDocument();
      expect(box()).toHaveValue('');

      await user.click(screen.getByRole('button', { name: 'Approve' }));
      const call = vi.mocked(resumeAgentChat).mock.calls[0];
      expect([call[2], call[7]]).toEqual(['approved', 'i-open']);
    });

    it('puts any other text back in the box, and takes it out of the conversation', async () => {
      await typeYesAfterReload('Add the date');
      await refuse(OPEN);
      expect(screen.getAllByText('Add the date')).toEqual([box()]);
    });

    it.each(['the request', 'the run'])('drops the old question when a reviewer is asked now: %s is refused', async (what) => {
      const user = await approveOldQuestion();
      await act(async () => {
        if (what === 'the request') return chatFails(reviewerWaitsError());
        chat({ type: 'thread_id', thread_id: 'thread-1' });
        chat(reviewerWaitsEvent);
        chatEnds();
      });
      const card = screen.getByRole('group', { name: 'Waiting for a reviewer' });
      expect(card).not.toHaveTextContent(/board|wants to use/);
      expect(screen.getByRole('alert')).toHaveTextContent("waiting for a reviewer's approval");
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      await user.click(screen.getByRole('button', { name: 'Leave' }));
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
    });

    it('shows only the sentence to somebody who may not read the question', async () => {
      await typeYesAfterReload();
      await refuse();
      expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
    });

    it('shows the waiting state when a reviewer answers the question', async () => {
      const user = await typeYesAfterReload();
      await refuse({ ...OPEN, notification_channel: 'approvals_page' });
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: true, thread_id: 'thread-1', outcome: 'ended', message: 'Terminated',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(terminateThread).toHaveBeenCalledWith('thread-1');
    });

    async function approveOldQuestion() {
      const user = await start();
      await asks((e) => chat(e), { notification_channel: 'chat', resume_run_id: undefined, interrupt_id: 'i-old' });
      await act(async () => chatEnds());
      await user.click(screen.getByRole('button', { name: 'Approve' }));
      expect(vi.mocked(resumeAgentChat).mock.calls[0][7]).toBe('i-old');
      return user;
    }

    it('replaces a question that was answered in a second tab by the one that is open now', async () => {
      const user = await approveOldQuestion();
      await refuse(OPEN);
      expect(screen.getAllByRole('button', { name: 'Approve' })).toHaveLength(1);
      expect(screen.getByText('the press')).toBeInTheDocument();
      expect(screen.queryByText('board')).not.toBeInTheDocument();
      expect(resumeAgentChat).toHaveBeenCalledTimes(1);
      await user.click(screen.getByRole('button', { name: 'Reject' }));
      const call = vi.mocked(resumeAgentChat).mock.calls[1];
      expect([call[2], call[7]]).toEqual(['rejected', 'i-open']);
    });

    it('does the same when the request itself is refused', async () => {
      await approveOldQuestion();
      await act(async () => chatFails(notShownError(OPEN)));
      expect(screen.getByText('the press')).toBeInTheDocument();
      expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
    });

    it('leaves the old question when the open one may not be read', async () => {
      await approveOldQuestion();
      await refuse();
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
    });

    it('keeps the question after another refusal of the request', async () => {
      await approveOldQuestion();
      await act(async () => chatFails(Object.assign(new Error('This conversation is busy.'), { status: 409 })));
      expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    });

    it('does not ask again when the agent fails at once after the answer', async () => {
      await approveOldQuestion();
      await act(async () => {
        chat({ type: 'thread_id', thread_id: 'thread-1' });
        chat({ type: 'error', message: 'The model is not reachable.' });
        chatEnds();
      });
      expect(screen.getByRole('alert')).toHaveTextContent('The model is not reachable.');
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
    });

    it('does not say that the answer failed when the connection was lost', async () => {
      await approveOldQuestion();
      await act(async () => chatFails(new TypeError('Failed to fetch')));
      expect(screen.getByRole('alert')).toHaveTextContent('The server may have received this');
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    });

    it('gives a message back when the question had to be ended', async () => {
      await typeYesAfterReload();
      await act(async () => {
        chat({ type: 'error', code: 'no_question_waiting', message: 'Please send your message again.' });
        chatEnds();
      });
      expect(box()).toHaveValue('yes');
      expect(box()).toBeEnabled();
    });
  });

  describe('the first message of a new chat', () => {
    /** Like the page: it selects the thread that the chat reports. */
    function Page() {
      const [selected, select] = useState<string | null>(null);
      return <AgentChatPanel agentId="a1" selectedThreadId={selected} onThreadChange={select} />;
    }

    async function sendFirst() {
      const user = userEvent.setup();
      render(<MemoryRouter><Page /></MemoryRouter>);
      await user.type(screen.getByPlaceholderText('Type a message...'), 'Write it');
      await user.click(screen.getByRole('button', { name: /send/i }));
      return user;
    }

    it('stays with its error when it fails', async () => {
      await sendFirst();
      await act(async () => chatFails(new Error('The model is not reachable.')));
      expect(screen.getByRole('alert')).toHaveTextContent('The model is not reachable.');
      expect(screen.getByText('Write it')).toBeInTheDocument();
    });

    it('stays with its answer', async () => {
      await sendFirst();
      expect(screen.getByText('Write it')).toBeInTheDocument();
      await act(async () => chat({ type: 'thread_id', thread_id: 'thread-1' }));
      await act(async () => {
        chat({ type: 'done', response: 'Written.' });
        chatEnds();
      });
      expect(screen.getByText('Write it')).toBeInTheDocument();
      expect(screen.getByText('Written.')).toBeInTheDocument();
    });

    it('is empty again when a new chat was started during a run', async () => {
      const user = await sendFirst();
      await act(async () => chat({ type: 'thread_id', thread_id: 'thread-1' }));
      await user.click(screen.getByTitle('Start new chat'));
      await act(async () => {
        chat({ type: 'done', response: 'Written.' });
        chatEnds();
      });
      expect(screen.queryByText('Written.')).not.toBeInTheDocument();
      expect(screen.queryByText('Write it')).not.toBeInTheDocument();
    });
  });

  describe('a history that is still loading', () => {
    const LOADING = 'Loading the conversation...';
    const box = () => screen.getByPlaceholderText('Type a message...');
    type History = Awaited<ReturnType<typeof getChatHistory>>;
    let loads: Record<string, { done: (text: string) => void; fails: (err: Error) => void }>;

    /** Like the page, with its list of conversations. */
    function Page() {
      const [selected, select] = useState<string | null>(null);
      return (
        <MemoryRouter>
          {['thread-a', 'thread-b'].map((id) => <button key={id} onClick={() => select(id)}>{id}</button>)}
          <AgentChatPanel agentId="a1" selectedThreadId={selected} onThreadChange={select} />
        </MemoryRouter>
      );
    }

    async function open() {
      loads = {};
      vi.mocked(getChatHistory).mockImplementation((_agent, id) => new Promise<History>((resolve, reject) => {
        loads[id] = {
          done: (content) => resolve({ thread_id: id, messages: [{ id: content, role: 'user', content, tool_calls: [] }] }),
          fails: reject,
        };
      }));
      const user = userEvent.setup();
      render(<Page />);
      await user.type(box(), 'Hello');
      await user.click(screen.getByRole('button', { name: 'thread-a' }));
      expect(screen.getByText(LOADING)).toBeInTheDocument();
      return user;
    }

    afterEach(() => {
      vi.mocked(getChatHistory).mockReset().mockResolvedValue({ thread_id: 't', messages: [] });
    });

    it('lets nothing be sent, says why, and is shown', async () => {
      const user = await open();
      const send = screen.getByRole('button', { name: 'Send' });
      expect(box()).toBeDisabled();
      expect(box()).toHaveAccessibleDescription(LOADING);
      expect(send).toBeDisabled();
      expect(send).toHaveAccessibleDescription(LOADING);
      await user.type(box(), '{Enter}');
      await user.click(send);
      expect(streamAgentChat).not.toHaveBeenCalled();

      await act(async () => loads['thread-a'].done('From A'));
      expect(screen.getByText('From A')).toBeInTheDocument();
      expect(screen.queryByText(LOADING)).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
      expect(box()).toHaveValue('Hello');
      expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled();
    });

    it('leaves nothing behind in a new chat, and loads when it is selected again', async () => {
      const user = await open();
      await user.click(screen.getByTitle('Start new chat'));
      expect(screen.queryByText(LOADING)).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
      await act(async () => loads['thread-a'].done('Too late'));
      expect(screen.queryByText('Too late')).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'thread-a' }));
      await act(async () => loads['thread-a'].done('From A'));
      expect(screen.getByText('From A')).toBeInTheDocument();
    });

    it('gives way to another conversation', async () => {
      const user = await open();
      await user.click(screen.getByRole('button', { name: 'thread-b' }));
      await act(async () => loads['thread-a'].done('From A'));
      expect(screen.queryByText('From A')).not.toBeInTheDocument();
      expect(screen.getByText(LOADING)).toBeInTheDocument();
      await act(async () => loads['thread-b'].done('From B'));
      expect(screen.getByText('From B')).toBeInTheDocument();
      expect(screen.queryByText(LOADING)).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
    });

    it('frees the box and says why when it fails', async () => {
      await open();
      await act(async () => loads['thread-a'].fails(new Error('The history is not reachable.')));
      expect(screen.getByRole('alert')).toHaveTextContent('The history is not reachable.');
      expect(screen.queryByText(LOADING)).not.toBeInTheDocument();
      expect(box()).toBeEnabled();
      expect(box()).not.toHaveAccessibleDescription();
    });

    it('is loaded also when React runs the effect twice', async () => {
      vi.mocked(getChatHistory).mockResolvedValue({
        thread_id: 'thread-a', messages: [{ id: 'm', role: 'user', content: 'From A', tool_calls: [] }],
      });
      render(<StrictMode><MemoryRouter><AgentChatPanel agentId="a1" selectedThreadId="thread-a" /></MemoryRouter></StrictMode>);
      expect(await screen.findByText('From A')).toBeInTheDocument();
      expect(box()).toBeEnabled();
    });
  });

  it('shows the top of a question, also when text arrived just before it', async () => {
    const order: string[] = [];
    const scrollTop = vi.spyOn(Element.prototype, 'scrollTop', 'set').mockImplementation(() => void order.push('bottom'));
    Element.prototype.scrollIntoView = () => void order.push('card');
    try {
      await start();
      await act(async () => chat({ type: 'chunk', content: 'I will send it.' }));
      await act(async () => {
        chat({ ...QUESTION, type: 'interrupt', notification_channel: 'chat', resume_run_id: undefined });
        chatEnds();
      });
      expect(order.at(-1)).toBe('card');
    } finally {
      scrollTop.mockRestore();
      delete (Element.prototype as Partial<Element>).scrollIntoView;
    }
  });

  it('says it when the stream ends without a last event, and keeps what was said', async () => {
    await start();
    await act(async () => {
      chat({ type: 'chunk', content: 'Half a memo' });
      chatEnds();
    });
    expect(screen.getByRole('alert')).toHaveTextContent('The connection ended before the server said how this ended.');
    expect(screen.getByText('Half a memo')).toBeInTheDocument();
    expect(screen.getByPlaceholderText('Type a message...')).toBeEnabled();
  });

  it.each([
    ['an answer', { type: 'done', response: 'Hello' }], ['a stop', { type: 'terminated' }],
  ] as [string, AgentChatEvent][])('says nothing of the connection after %s, also when that drops then', async (_what, event) => {
    await start();
    await act(async () => {
      chat(event);
      chatFails(new TypeError('Failed to fetch'));
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('Type a message...')).toBeEnabled();
  });

  it('shows no spinner beside an error', async () => {
    await start();
    await act(async () => chat({ type: 'thinking', content: 'Let me see.' }));
    expect(screen.getByText('Thinking…')).toBeInTheDocument();
    await act(async () => chat({ type: 'error', message: 'No model.' }));
    expect(screen.getByRole('alert')).toHaveTextContent('No model.');
    expect(screen.queryByTestId('run-status')).not.toBeInTheDocument();
    act(() => screen.getByRole('button', { name: 'Agent Reasoning' }).click());
    expect(screen.getByText('Let me see.')).toBeInTheDocument();
    await act(async () => chatEnds());
    expect(screen.getByRole('alert')).toHaveTextContent('No model.');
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
        chat({ type: 'error', code: 'no_question_waiting', message: NONE });
        chatEnds();
      });
      expect(screen.getByRole('alert')).toHaveTextContent(NONE);
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      expect(screen.getByPlaceholderText('Type a message...')).toBeEnabled();
    });

    it('comes back when the answer was not passed on', async () => {
      await answerInChat();
      await act(async () => chatFails(Object.assign(new Error('Your answer could not be passed on. Please try again.'), { status: 503 })));
      expect(screen.getByRole('alert')).toHaveTextContent('could not be passed on');
      expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
    });
  });
});
