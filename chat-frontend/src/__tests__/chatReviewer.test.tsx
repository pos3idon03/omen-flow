import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { listApprovals } from '../api/approvals';
import { terminateThread } from '../api/chat';
import { getRunStatus, startRun, terminateRun } from '../api/runs';
import { stopWatching } from '../stores/runTurn';
import { useChatStore } from '../stores/chatStore';
import { approvalRow, failureEvent, guardEvent, RUN_OF_ROW, reviewerWaitsError, TIMED_OUT } from './approvalRow';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, records, streams, write } from './chatServer';
import type { Approval } from '../types/approval';
import type { Conversation } from '../types/chat';
import type { SSEEvent, StopOutcome } from '../types/execution';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);

const WAITS = {
  type: 'interrupt' as const, workflow_id: 'wf', ...guardEvent({ to: 'board' }), interrupt_id: 'i1',
  notification_channel: 'approvals_page', resume_run_id: RUN_OF_ROW,
};
const NEXT_RUN = 'f'.repeat(32);
const box = () => screen.queryByRole('textbox', { name: 'Message' });
const card = () => screen.queryByRole('group', { name: 'Waiting for a reviewer' });
const list = (where: 'to_receive' | 'done', row: Partial<Approval> = {}) =>
  vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [], done: [], [where]: [approvalRow(row)] });
const stopAnswers = (outcome: StopOutcome, message = outcome) =>
  ({ terminated: outcome === 'ended', outcome, message, thread_id: 'thread-1' });
const events = async (...sent: SSEEvent[]) => {
  for (const event of sent) await act(async () => last().send(event));
};

async function waiting(event: SSEEvent = WAITS, conversation: Conversation = CONVERSATION) {
  await openPage(conversation);
  await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
  const run = last();
  await act(async () => run.send(event));
  render(<MemoryRouter><ChatView /></MemoryRouter>);
  return userEvent.setup();
}

describe('a question for a reviewer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    stopWatching();
    forget();
    Element.prototype.scrollIntoView = vi.fn();
    list('to_receive');
    vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  });

  it('takes the place of the box, and says what waits and for whom', async () => {
    await waiting();
    expect(card()).toBeInTheDocument();
    expect(box()).not.toBeInTheDocument();
    expect(screen.getByText('A member of Finance answers this.')).toBeInTheDocument();
    expect(screen.getByText('board')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open approvals/i })).toHaveAttribute('href', '/approvals');
    expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it.each([
    ['a workflow', CONVERSATION], ['an agent', AGENT_CONVERSATION],
  ])('goes on here after the answer, in the one record: %s', async (_who, conversation) => {
    await waiting(WAITS, conversation);
    expect(last().id).toBe(RUN_OF_ROW);
    await events({ type: 'chunk', node: 'Writer' });
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByTestId('running-dialog')).toBeInTheDocument();
    await events({ type: 'done', response: 'Sent.' });
    expect(contents()).toEqual(['user: Write it', 'assistant: Sent.']);
    expect(box()).toBeEnabled();
    expect(records).toHaveLength(1);
    expect(records[0]).toMatchObject({ query: 'Write it', response: 'Sent.', message_type: 'exchange' });
  });

  it('can be left when it was answered so long ago that the rest is gone', async () => {
    list('done', { status: 'approved', resolved_at: new Date(Date.now() - 2 * 3_600_000).toISOString() });
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'pending' });
    const user = await waiting();
    expect(screen.getByRole('group', { name: 'No longer waiting for a reviewer' })).toHaveTextContent(/rest cannot be shown here/);
    expect(screen.queryByText(/appears here|answers this/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(box()).toBeEnabled();
    expect(screen.queryByText(/can still answer it/)).not.toBeInTheDocument();
    expect(screen.getByText(/This no longer waits for a reviewer/)).toBeInTheDocument();
  });

  it('says that nobody answered in time, and goes on here', async () => {
    list('done', approvalRow({ ...TIMED_OUT, resolved_at: new Date().toISOString() }));
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'running' });
    await waiting();
    expect(screen.getByRole('group', { name: 'No answer in time' })).toHaveTextContent(/The rest appears here soon/);
    expect(screen.queryByText(/has answered|answers this/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    await events({ type: 'done', response: 'Not sent.' });
    expect(contents()).toEqual(['user: Write it', 'assistant: Not sent.']);
  });

  it('can be left when nobody answered in time and the rest is gone', async () => {
    list('done', approvalRow({ ...TIMED_OUT, resolved_at: new Date(Date.now() - 2 * 3_600_000).toISOString() }));
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'pending' });
    const user = await waiting();
    expect(screen.getByRole('group', { name: 'No longer waiting for a reviewer' })).toHaveTextContent(/rest cannot be shown here/);
    expect(screen.queryByRole('button', { name: 'Stop' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(box()).toBeEnabled();
    expect(screen.getByText(/^This no longer waits for a reviewer/)).toBeInTheDocument();
    expect(screen.queryByText(/reviewer has answered|can still answer/)).not.toBeInTheDocument();
  });

  it('waits again when the next question has a run of its own', async () => {
    await waiting();
    await events({ ...WAITS, interrupt_id: 'i2', interrupt_prompt: 'Writer wants to send it again', resume_run_id: NEXT_RUN });
    expect(last().id).toBe(NEXT_RUN);
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send it again']);
    expect(records).toHaveLength(1);
    expect(records[0].metadata).toMatchObject({ interrupt_id: 'i2', resume_run_id: NEXT_RUN });
    await events({ type: 'done', response: 'Sent.' });
    expect(contents()).toEqual(['user: Write it', 'assistant: Sent.']);
  });

  it('waits on after a reload, with the action from the list of approvals', async () => {
    await waiting();
    stopWatching();
    streams.length = 0;
    await act(() => openPage(CONVERSATION));
    expect(streams.map((s) => s.id)).toEqual([RUN_OF_ROW]);
    expect(card()).toBeInTheDocument();
    expect(await screen.findByText('board')).toBeInTheDocument();
    await events({ type: 'done', response: 'Sent.' });
    expect(contents()).toEqual(['user: Write it', 'assistant: Sent.']);
    expect(records).toHaveLength(1);
  });

  it('is not followed twice when its conversation is opened again', async () => {
    const other = { ...CONVERSATION, id: 'c2', threadId: 'thread-2' };
    await openPage(CONVERSATION, other);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
    await events(WAITS);
    await useChatStore.getState().switchConversation('c2');
    await useChatStore.getState().switchConversation('c1');
    expect(streams.map((s) => s.id)).toEqual(['run-1', RUN_OF_ROW]);

    // The rest comes into its own conversation.
    await useChatStore.getState().switchConversation('c2');
    await events({ type: 'done', response: 'Sent.' });
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: Sent.']);
    expect(contents('c2')).toEqual([]);
  });

  it('stays in the conversation with the reason when it was closed without an answer', async () => {
    list('done', { status: 'superseded', metadata: { ...approvalRow().metadata, closed_by: 'answered_elsewhere' } });
    await waiting();
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByText('The question was closed: it was answered in another place.')).toBeInTheDocument();
    expect(box()).toBeEnabled();
    await act(() => openPage(CONVERSATION));
    expect(card()).not.toBeInTheDocument();
  });

  it('says what a tool that keeps failing is about', async () => {
    await waiting({ type: 'interrupt', workflow_id: 'wf', ...failureEvent, resume_run_id: RUN_OF_ROW });
    expect(screen.getByText(/keeps failing/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument();
  });

  it('can be left when the rest cannot be shown here', async () => {
    const user = await waiting({ ...WAITS, resume_run_id: undefined });
    expect(screen.getByText('The rest cannot be shown here. Ask again after the answer.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(card()).not.toBeInTheDocument();
    expect(screen.getByText(/You left this question/)).toBeInTheDocument();
    expect(box()).toBeEnabled();

    // It is still open, so a new request is not taken.
    vi.mocked(startRun).mockRejectedValueOnce(reviewerWaitsError());
    await user.type(box()!, 'Another memo{Enter}');
    expect(card()).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent("waiting for a reviewer's approval");
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(box()).toHaveValue('Another memo');
  });

  it.each([['at once', false], ['when the server can be reached again', true]])(
    'that was left stays closed after a reload, as the server is told %s', async (_when, isLost) => {
      if (isLost) history.closeQuestion.mockRejectedValueOnce(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
      const user = await waiting({ ...WAITS, resume_run_id: undefined });
      await user.click(screen.getByRole('button', { name: 'Leave' }));
      await act(async () => { window.dispatchEvent(new Event('online')); });
      expect(history.closeQuestion).toHaveBeenCalledTimes(isLost ? 2 : 1);
      expect(records[0].metadata?.closed_reason).toMatch(/You left this question/);
      await act(() => openPage(CONVERSATION));
      expect(card()).not.toBeInTheDocument();
      expect(screen.getByText(/You left this question/)).toBeInTheDocument();
      expect(box()).toBeEnabled();
    },
  );

  it('cannot go on here when its run is refused', async () => {
    await waiting();
    await act(async () => last().fail(new Error('Not your run.')));
    expect(screen.getByRole('alert')).toHaveTextContent('Not your run.');
    expect(screen.getByRole('button', { name: 'Leave' })).toBeInTheDocument();
  });

  describe('and Stop', () => {
    it('ends it, and the next message is a new request', async () => {
      const user = await waiting();
      vi.mocked(terminateRun).mockResolvedValue(stopAnswers('ended'));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(terminateRun).toHaveBeenCalledWith(RUN_OF_ROW);
      expect(card()).not.toBeInTheDocument();
      expect(screen.getByText('This was stopped.')).toBeInTheDocument();
      expect(last().controller.signal.aborted).toBe(true);
      await user.type(box()!, 'Another memo{Enter}');
      expect(startRun).toHaveBeenCalledTimes(2);
    });

    it.each(['over', 'unknown'] as const)('leaves it with the reason when nothing waits any more: %s', async (outcome) => {
      const user = await waiting();
      vi.mocked(terminateRun).mockResolvedValue(stopAnswers(outcome, 'This run is over.' as never));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(card()).not.toBeInTheDocument();
      expect(screen.getByText('This run is over.')).toBeInTheDocument();
    });

    it.each([
      ['failed', () => Promise.resolve(stopAnswers('failed', 'I could not find out.' as never)), 'I could not find out.'],
      ['a refusal', () => Promise.reject(Object.assign(new Error('You may not stop this.'), { status: 403 })), 'You may not stop this.'],
    ])('keeps it when the stop did not work: %s', async (_what, reply, text) => {
      const user = await waiting();
      vi.mocked(terminateRun).mockImplementation(reply);
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(screen.getByRole('alert')).toHaveTextContent(text);
      expect(card()).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('does not touch what came in the meantime', async () => {
      let reply!: (value: ReturnType<typeof stopAnswers>) => void;
      vi.mocked(terminateRun).mockReturnValue(new Promise((resolve) => { reply = resolve; }));
      const user = await waiting();
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();
      await events({ type: 'done', response: 'Sent.' });
      await user.type(box()!, 'Another memo{Enter}');
      await act(async () => reply(stopAnswers('over', 'This run is over.' as never)));
      expect(screen.queryByText('This run is over.')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('names the thread when the run is not known', async () => {
      const user = await waiting({ ...WAITS, resume_run_id: undefined });
      vi.mocked(terminateThread).mockResolvedValue(stopAnswers('ended'));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(terminateThread).toHaveBeenCalledWith('thread-1');
      expect(card()).not.toBeInTheDocument();
    });
  });

  it('that came while the page was closed is followed once its conversation is open', async () => {
    await openPage(CONVERSATION);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
    emptyPage();
    streams.length = 0;
    write('run-1', WAITS);
    await act(() => openPage(CONVERSATION));
    await events({ type: 'done', response: 'Sent.' });
    expect(contents()).toEqual(['user: Write it', 'assistant: Sent.']);
    expect(records).toHaveLength(1);
  });

  it('shows the result when the run that went on has ended while the page slept, and its events are gone', async () => {
    await waiting();
    write(RUN_OF_ROW, { type: 'done', response: 'Sent.' });
    list('done', { status: 'approved', resolved_at: new Date(Date.now() - 2 * 3_600_000).toISOString() });
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'pending' });
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    await vi.waitFor(() => expect(contents()).toEqual(['user: Write it', 'assistant: Sent.']));
    expect(card()).not.toBeInTheDocument();
    expect(box()).toBeEnabled();
  });

  it('that was answered on the approvals page here opens its conversation', async () => {
    await waiting();
    const convId = useChatStore.getState().subscribeToApprovalRun(RUN_OF_ROW, 'thread-1');
    expect(convId).toBe('c1');
    expect(streams.filter((s) => s.id === RUN_OF_ROW)).toHaveLength(1);
    expect(useChatStore.getState().subscribeToApprovalRun(RUN_OF_ROW, 'thread of somebody else')).toBeNull();
  });
});
