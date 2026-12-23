import { useState } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ExecuteModal from '../components/modals/ExecuteModal';
import apiClient from '../api/client';
import { listApprovals } from '../api/approvals';
import {
  approvalRow, failureEvent, guardEvent, NOT_IN_FULL, notShownError, notShownEvent, openQuestion, PARTLY_DONE, REVIEW,
  reviewerWaitsError, reviewerWaitsEvent, RUN_OF_ROW, TIMED_OUT, TOO_LONG,
} from './approvalRow';
import { terminateThread } from '../api/execution';
import { followRun, getRunStatus, resumeRun, startRun, terminateRun, withdrawRequest } from '../api/runs';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn() }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), followRun: vi.fn(), terminateRun: vi.fn(), getRunStatus: vi.fn(), getLatestRun: vi.fn(), withdrawRequest: vi.fn(),
}));

type Event = { type: string; [key: string]: unknown };
let send: (event: Event) => void;

const tell = (event: Event) => act(async () => send(event));

async function start() {
  const user = userEvent.setup();
  render(<MemoryRouter><ExecuteModal open workflowId="wf" onClose={vi.fn()} /></MemoryRouter>);
  await user.type(screen.getByLabelText('Message'), 'Go');
  await user.click(screen.getByRole('button', { name: 'Run' }));
  return user;
}

describe('ExecuteModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [], done: [] });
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

  it('says what the workflow does now, so that a step of minutes does not look stuck', async () => {
    await start();
    await tell({ type: 'status', phase: 'thinking', label: 'Making the video' });
    const line = screen.getByText('Making the video').parentElement!;
    const before = line.parentElement!.childElementCount;
    await tell({ type: 'status', phase: 'making_video', label: 'Making the video (1:20)' });
    expect(screen.getByText('Making the video (1:20)')).toHaveAttribute('role', 'status');
    expect(line.parentElement!.childElementCount).toBe(before); // no empty line for each
    await tell({ type: 'done', response: 'Finished.' });
    expect(screen.queryByText(/Making the video/)).not.toBeInTheDocument();
  });

  it('shows a video of the answer in a player', async () => {
    const address = '/api/storage/v1/object/sign/attachments/agent-outputs/video/1_generated_video.mp4';
    vi.spyOn(apiClient, 'post').mockResolvedValue({ data: { signed_url: `${address}?token=new` } });
    await start();
    await tell({ type: 'done', response: `[Generated video](https://app.example${address}?token=old)` });
    await waitFor(() => expect(document.querySelector('video')).toHaveAttribute('src', `${address}?token=new`));
  });

  it('says which file is read and which one is done', async () => {
    await start();
    await tell({ type: 'doc_progress', index: 0, filename: 'a.jpg' });
    await tell({ type: 'doc_progress', index: 1, filename: 'b.jpg' });
    await tell({ type: 'doc_done', index: 1, filename: 'b.jpg' });
    expect(screen.getByText('Processing a.jpg...')).toBeInTheDocument();
    expect(screen.getByText('[doc done] b.jpg')).toBeInTheDocument();
  });

  it('lets the person answer a question that is asked in the chat', async () => {
    const user = await start();
    await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat', interrupt_id: 'i-year' });
    expect(screen.getByText('Which year?')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Your answer'), '2026');
    await user.click(screen.getByRole('button', { name: /answer/i }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 't1', '2026', undefined, 'i-year', expect.any(String));
    expect(vi.mocked(followRun).mock.calls.at(-1)![0]).toBe('r2');
  });

  it('leaves the answer mode when no question waits', async () => {
    const user = await start();
    await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat' });
    vi.mocked(resumeRun).mockRejectedValue(
      Object.assign(new Error('There is no question waiting for an answer.'), { code: 'no_question_waiting' }),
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

  it('says that the server may have received a request when nobody can tell', async () => {
    vi.mocked(withdrawRequest).mockRejectedValue(Object.assign(new Error('Not Found'), { status: 404 }));
    const lost = Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' });
    vi.mocked(startRun).mockRejectedValueOnce(lost);
    const user = await start();
    expect(await screen.findByRole('alert')).toHaveTextContent('The server may have received this');
    expect(screen.getByLabelText('Message')).toHaveValue('Go');
    vi.mocked(startRun).mockRejectedValueOnce(Object.assign(new Error('The queue is full.'), { status: 503, refused: true }));
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/^The queue is full.$/);
  });

  it('shows an error event', async () => {
    await start();
    await tell({ type: 'error', message: 'The model is not reachable.' });
    expect(screen.getByRole('alert')).toHaveTextContent('The model is not reachable.');
    expect(screen.getByRole('button', { name: 'Run' })).toBeInTheDocument();
  });

  it('shows why a question was closed, and does not call it stopped', async () => {
    await start();
    await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
    expect(screen.getByRole('group', { name: 'Waiting for a reviewer' })).toHaveFocus();
    await tell({ type: 'terminated', message: 'The plan has ended.' });
    expect(screen.getByText('The plan has ended.')).toBeInTheDocument();
    expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Message')).toHaveFocus();
  });

  it('learns from the list of approvals that the question is out of date', async () => {
    const metadata = { ...approvalRow().metadata, closed_by: 'out_of_date' };
    vi.mocked(listApprovals).mockResolvedValue({
      to_give: [], to_receive: [], done: [approvalRow({ status: 'superseded', metadata })],
    });
    await start();
    await tell({ type: 'interrupt', notification_channel: 'slack', resume_run_id: RUN_OF_ROW });
    expect(await screen.findByText(/question was closed/)).toBeInTheDocument();
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
  });

  it('starts a new conversation after a question was left', async () => {
    const user = await start();
    await tell({ type: 'interrupt', notification_channel: 'slack', resume_run_id: 'r9' });
    await user.click(await screen.findByRole('button', { name: 'Leave' }));
    const sentence = 'You left this question. A reviewer can still answer it under Approvals. '
      + 'The next Run starts a new conversation.';
    expect(screen.getByText(sentence)).toBeInTheDocument();
    expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();

    await user.type(screen.getByLabelText('Message'), ' again');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(startRun).toHaveBeenLastCalledWith('wf', 'Go again', undefined, undefined, expect.any(String));
    expect(screen.queryByText(sentence)).not.toBeInTheDocument();
  });

  it('says that nobody answered in time, not that a reviewer did', async () => {
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'running' });
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [], to_receive: [], done: [approvalRow(TIMED_OUT)] });
    await start();
    await tell({ type: 'interrupt', notification_channel: 'slack', resume_run_id: RUN_OF_ROW });
    const card = await screen.findByRole('group', { name: 'No answer in time' });
    expect(card).toHaveTextContent('This counts as rejected. The rest appears here soon.');
    expect(card).not.toHaveTextContent('has answered');
  });

  it('says that the rest is gone when it was answered long ago, and starts anew after it was left', async () => {
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: RUN_OF_ROW, status: 'pending' });
    vi.mocked(listApprovals).mockResolvedValue({
      to_give: [], to_receive: [], done: [approvalRow({ status: 'approved', resolved_at: '2026-12-01T11:00:00Z' })],
    });
    const user = await start();
    await tell({ type: 'interrupt', notification_channel: 'slack', resume_run_id: RUN_OF_ROW });
    expect(await screen.findByRole('group', { name: 'No longer waiting for a reviewer' })).toHaveTextContent('cannot be shown here any more');
    expect(screen.queryByRole('button', { name: /stop/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Leave' }));
    expect(screen.getByText(
      'This no longer waits for a reviewer. What came of it cannot be shown here any more. The next Run starts a new conversation.',
    )).toBeInTheDocument();

    await user.type(screen.getByLabelText('Message'), ' again');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(startRun).toHaveBeenLastCalledWith('wf', 'Go again', undefined, undefined, expect.any(String));
  });

  it('starts a new conversation after it was closed with an open question', async () => {
    const user = userEvent.setup();
    function Page() {
      const [open, setOpen] = useState(true);
      return (
        <MemoryRouter>
          <button onClick={() => setOpen(true)}>Execute</button>
          <ExecuteModal open={open} workflowId="wf" onClose={() => setOpen(false)} />
        </MemoryRouter>
      );
    }
    render(<Page />);
    await user.type(screen.getByLabelText('Message'), 'Go');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat', interrupt_id: 'i1' });
    await user.click(screen.getByRole('button', { name: 'Close' }));
    await user.click(screen.getByRole('button', { name: 'Execute' }));

    expect(screen.queryByText(/Which year/)).not.toBeInTheDocument();
    expect(screen.queryByText('t1')).not.toBeInTheDocument();
    await user.type(screen.getByLabelText('Message'), 'yes');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    expect(startRun).toHaveBeenLastCalledWith('wf', 'yes', undefined, undefined, expect.any(String));
    expect(resumeRun).not.toHaveBeenCalled();
  });

  it.each(['chat', 'slack'])('shows the instruction of a human step with its content: %s', async (notification_channel) => {
    await start();
    await tell({
      type: 'interrupt', interrupt_type: 'input', interrupt_prompt: 'Check the numbers', interrupt_content: 'Draft: 12',
      approval_metadata: REVIEW, notification_channel,
    });
    expect(screen.getByText('Check the numbers')).toBeInTheDocument();
    expect(screen.getByText('Draft: 12')).toBeInTheDocument();
  });

  it.each(['chat', 'slack'])('shows a table as a table, and loads no image: %s', async (notification_channel) => {
    await start();
    await tell({
      type: 'interrupt', interrupt_type: 'input', interrupt_prompt: '**Supplier:** Acme',
      interrupt_content: '| Item | Price |\n| --- | --- |\n| Desk | 120 |\n\n![x](https://host.example/p.png?d=1)',
      approval_metadata: REVIEW, notification_channel,
    });
    expect(screen.getByRole('cell', { name: 'Desk' })).toBeInTheDocument();
    expect(screen.getByText('Supplier:').tagName).toBe('STRONG');
    expect(document.querySelector('img')).toBeNull();
    expect(screen.getByRole('dialog')).toHaveTextContent('https://host.example/p.png?d=1');
  });

  it('shows the arguments of a guarded tool exactly', async () => {
    await start();
    await tell({
      ...guardEvent({ command: 'rm ~~-rf~~ /' }), type: 'interrupt', notification_channel: 'slack', resume_run_id: 'r9',
    });
    expect(screen.getByText('Send Memo')).toBeInTheDocument();
    expect(screen.getByText('rm ~~-rf~~ /')).toBeInTheDocument();
  });

  it.each(['closed', 'removed'])('stops looking for an answer when it is %s', async (how) => {
    const user = userEvent.setup();
    const { unmount } = render(<MemoryRouter><ExecuteModal open workflowId="wf" onClose={vi.fn()} /></MemoryRouter>);
    const followed = new AbortController();
    await user.type(screen.getByLabelText('Message'), 'Go');
    await user.click(screen.getByRole('button', { name: 'Run' }));
    vi.mocked(followRun).mockReturnValue(followed);
    await tell({ type: 'interrupt', notification_channel: 'slack', resume_run_id: 'r9' });
    expect(followed.signal.aborted).toBe(false);
    if (how === 'closed') await user.click(screen.getByRole('button', { name: 'Close' }));
    else unmount();
    expect(followed.signal.aborted).toBe(true);
  });

  describe('a tool that this person decides about', () => {
    const ask = (event: object) => tell({ ...event, type: 'interrupt' });

    it.each([
      ['Approve', '', 'approved'],
      ['Reject', '', 'rejected'],
      ['Reject', 'Too early', 'rejected: Too early'],
    ])('answers with a button, and cannot be answered in free text: %s %s', async (name, comment, answer) => {
      const user = await start();
      const body = `${'x'.repeat(3000)} the end`;
      await ask(guardEvent({ body }));
      expect(screen.getByRole('group', { name: 'Tool Approval Required' })).toHaveFocus();
      expect(screen.getByText(body)).toBeInTheDocument();
      expect(screen.queryByLabelText('Your answer')).not.toBeInTheDocument();
      if (comment) await user.type(screen.getByLabelText('Comment (optional)'), comment);
      await user.click(screen.getByRole('button', { name }));
      expect(resumeRun).toHaveBeenCalledWith('wf', 't1', answer, undefined, 'i1', expect.any(String));
      expect(vi.mocked(followRun).mock.calls.at(-1)![0]).toBe('r2');
    });

    it.each([
      ['it is too long', guardEvent({ to: 'board' }, { too_long: true }), TOO_LONG],
      ['it is cut without saying so', guardEvent({ to: 'board', body: 'a\n… (shortened)' }), NOT_IN_FULL],
      ['the arguments are missing', { ...guardEvent({ to: 'board' }), approval_metadata: undefined }, NOT_IN_FULL],
    ])('can only be rejected when %s', async (_why, event, reason) => {
      await start();
      await ask(event);
      expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
      expect(screen.getByRole('button', { name: 'Approve' })).toHaveAccessibleDescription(reason);
      expect(screen.getByRole('button', { name: 'Reject' })).toBeEnabled();
    });

    it('stays when the answer was not passed on', async () => {
      const user = await start();
      await ask(guardEvent({ to: 'board' }));
      vi.mocked(resumeRun).mockRejectedValue(new Error('This conversation is busy.'));
      await user.click(screen.getByRole('button', { name: 'Approve' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('This conversation is busy.');
      expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    });

    it('uses the same words for a failing tool', async () => {
      const user = await start();
      await ask({ ...failureEvent, notification_channel: 'chat' });
      expect(screen.getByText(/keeps failing. Should the agent try it again/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Go on without it' })).toBeEnabled();
      await user.click(screen.getByRole('button', { name: 'Try again' }));
      expect(resumeRun).toHaveBeenCalledWith('wf', 't1', 'approved', undefined, 'i2', expect.any(String));
    });
  });

  it.each([
    ['a tool', guardEvent({ to: 'board' })],
    ['another step', {
      interrupted: true, interrupt_id: 'i1', interrupt_prompt: 'Check the draft', interrupt_node: 'Check',
      interrupt_type: 'input', agent_name: 'Check', approval_metadata: REVIEW!,
    }],
  ])('shows the warning when it asks again, and follows the new run: %s', async (_kind, event) => {
    await start();
    const asked = { ...event, type: 'interrupt', notification_channel: 'approvals_page' };
    await tell({ ...asked, resume_run_id: 'r9' });
    await tell({
      ...asked, resume_run_id: 'r10', approval_metadata: { ...event.approval_metadata, note: PARTLY_DONE },
    });
    expect(screen.getByRole('note', { name: 'Warning' })).toHaveTextContent(PARTLY_DONE);
    expect(vi.mocked(followRun).mock.calls.map((c) => c[0])).toEqual(['r1', 'r9', 'r10']);
  });

  describe('an answer to another question than the open one', () => {
    const OPEN = openQuestion({ to: 'the press' });

    /** Another tab asked something in the same conversation. */
    async function typeInConversation(text: string, refused: Error) {
      const user = await start();
      await tell({ type: 'done', response: 'Finished.' });
      vi.mocked(startRun).mockClear().mockRejectedValue(refused);
      await user.clear(screen.getByLabelText('Message'));
      await user.type(screen.getByLabelText('Message'), text);
      await user.click(screen.getByRole('button', { name: 'Run' }));
      return user;
    }

    it('shows the question, and approves nothing until it is clicked', async () => {
      const user = await typeInConversation('yes', notShownError(OPEN));
      expect(screen.getByRole('group', { name: 'Tool Approval Required' })).toHaveTextContent('the press');
      expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
      expect(startRun).toHaveBeenCalledTimes(1);
      expect(resumeRun).not.toHaveBeenCalled();
      await user.click(screen.getByRole('button', { name: 'Approve' }));
      expect(resumeRun).toHaveBeenCalledWith('wf', 't1', 'approved', undefined, 'i-open', expect.any(String));
      // The typed approval is not left in the box for later.
      await tell({ type: 'done', response: 'Sent.' });
      expect(screen.getByLabelText('Message')).toHaveValue('');
    });

    it('shows only the sentence to somebody who may not read it, and keeps the text', async () => {
      await typeInConversation('yes', notShownError());
      expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
      expect(screen.getByLabelText('Message')).toHaveValue('yes');
    });

    it('shows the waiting state when a reviewer answers it, and can stop that', async () => {
      const user = await typeInConversation('Add the date', reviewerWaitsError());
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
      expect(screen.getByRole('alert')).toHaveTextContent("waiting for a reviewer's approval");
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: true, thread_id: 't1', outcome: 'ended', message: 'Terminated',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(terminateThread).toHaveBeenCalledWith('t1');
      expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
      expect(screen.getByLabelText('Message')).toHaveValue('Add the date');
    });

    it.each(['the request', 'the run'])('drops the old question when a reviewer is asked now: %s is refused', async (what) => {
      const user = await start();
      await tell({ ...guardEvent({ to: 'board' }), type: 'interrupt', interrupt_id: 'i-old' });
      if (what === 'the request') vi.mocked(resumeRun).mockRejectedValueOnce(reviewerWaitsError());
      await user.click(screen.getByRole('button', { name: 'Approve' }));
      if (what === 'the run') await tell(reviewerWaitsEvent);
      expect(screen.getByRole('group', { name: 'Waiting for a reviewer' })).not.toHaveTextContent(/board|wants to use/);
      expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
      vi.mocked(terminateThread).mockResolvedValue({
        terminated: true, thread_id: 't1', outcome: 'ended', message: 'Terminated',
      });
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(terminateThread).toHaveBeenCalledWith('t1');
    });

    it.each(['the request', 'the run'])('replaces a question that a second tab has answered: %s is refused', async (what) => {
      const user = await start();
      await tell({ ...guardEvent({ to: 'board' }), type: 'interrupt', interrupt_id: 'i-old' });
      if (what === 'the request') vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(OPEN));
      await user.click(screen.getByRole('button', { name: 'Approve' }));
      if (what === 'the run') await tell(notShownEvent(OPEN));
      expect(vi.mocked(resumeRun).mock.calls[0][4]).toBe('i-old');
      expect(screen.getByText('the press')).toBeInTheDocument();
      expect(screen.queryByText('board')).not.toBeInTheDocument();
      expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
      expect(resumeRun).toHaveBeenCalledTimes(1);
      await user.click(screen.getByRole('button', { name: 'Approve' }));
      expect(vi.mocked(resumeRun).mock.calls[1][4]).toBe('i-open');
    });

    it('does not take the comment on the old action over to the open one', async () => {
      const user = await start();
      await tell({ ...guardEvent({ to: 'board' }), type: 'interrupt', interrupt_id: 'i-old' });
      vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(OPEN));
      await user.type(screen.getByLabelText('Comment (optional)'), 'Too early');
      await user.click(screen.getByRole('button', { name: 'Reject' }));
      expect(screen.getByText('the press')).toBeInTheDocument();
      expect(screen.getByLabelText('Comment (optional)')).toHaveValue('');
      expect(screen.getByRole('group', { name: 'Tool Approval Required' })).toHaveFocus();
    });

    it('keeps a typed answer in the box when another question is open', async () => {
      const user = await start();
      const asked = { type: 'interrupt', interrupt_type: 'input', notification_channel: 'chat' };
      await tell({ ...asked, interrupt_prompt: 'Which year?', interrupt_id: 'i-old' });
      vi.mocked(resumeRun).mockRejectedValue(
        notShownError({ ...asked, interrupt_prompt: 'Which month?', interrupt_id: 'i-open' }),
      );
      await user.type(screen.getByLabelText('Your answer'), '2026');
      await user.click(screen.getByRole('button', { name: /answer/i }));
      expect(screen.getByText('Which month?')).toBeInTheDocument();
      expect(screen.queryByText('Which year?')).not.toBeInTheDocument();
      expect(screen.getByLabelText('Your answer')).toHaveValue('2026');
    });
  });

  describe('Stop', () => {
    it('still stops a run that was starting when the window was closed', async () => {
      const user = userEvent.setup();
      let started!: (run: Awaited<ReturnType<typeof startRun>>) => void;
      vi.mocked(startRun).mockReturnValue(new Promise((r) => { started = r; }));
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'not_begun', message: '' });
      render(<MemoryRouter><ExecuteModal open workflowId="wf" onClose={vi.fn()} /></MemoryRouter>);
      await user.type(screen.getByLabelText('Message'), 'Go');
      await user.click(screen.getByRole('button', { name: 'Run' }));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await user.click(screen.getByRole('button', { name: 'Close' }));
      await act(async () => started({ run_id: 'r-new', thread_id: 't1', status: 'queued' }));
      expect(terminateRun).toHaveBeenCalledWith('r-new');
      expect(followRun).not.toHaveBeenCalled();
    });

    it.each(['reply first', 'event first'])('lets the next run be stopped: %s', async (order) => {
      const user = await start();
      await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
      let answer!: (value: Awaited<ReturnType<typeof terminateRun>>) => void;
      vi.mocked(terminateRun).mockReturnValue(new Promise((r) => { answer = r; }));
      await user.click(screen.getByRole('button', { name: /stop/i }));
      const reply = () => act(async () => answer({ terminated: true, outcome: 'ended', message: 'Terminated' }));
      const event = () => tell({ type: 'terminated', message: 'This run was stopped.' });
      if (order === 'reply first') { await reply(); await event(); } else { await event(); await reply(); }

      await user.type(screen.getByLabelText('Message'), 'Again');
      await user.click(screen.getByRole('button', { name: 'Run' }));
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
    });

    it('stops a run that is still starting, not the one before', async () => {
      const user = await start();
      await tell({ type: 'done', response: 'Finished.' });
      let started!: (run: Awaited<ReturnType<typeof startRun>>) => void;
      vi.mocked(startRun).mockReturnValue(new Promise((r) => { started = r; }));
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'not_begun', message: 'Cancellation requested' });
      await user.click(screen.getByRole('button', { name: 'Run' }));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      expect(screen.getByRole('button', { name: 'Stopping...' })).toBeDisabled();
      expect(terminateRun).not.toHaveBeenCalled();

      await act(async () => started({ run_id: 'r-new', thread_id: 't1', status: 'queued' }));
      expect(vi.mocked(terminateRun).mock.calls).toEqual([['r-new']]);
      await tell({ type: 'terminated' });
      expect(screen.getByText('[stopped]')).toBeInTheDocument();
    });

    it('can be used again when that run did not start', async () => {
      const user = await start();
      await tell({ type: 'done' });
      let fails!: (err: Error) => void;
      vi.mocked(startRun).mockReturnValueOnce(new Promise((_r, reject) => { fails = reject; }));
      await user.click(screen.getByRole('button', { name: 'Run' }));
      await user.click(screen.getByRole('button', { name: 'Stop' }));
      await act(async () => fails(new Error('busy')));
      await user.click(screen.getByRole('button', { name: 'Run' }));
      expect(screen.getByRole('button', { name: 'Stop' })).toBeEnabled();
      expect(terminateRun).not.toHaveBeenCalled();
    });

    it('leaves a question that is over', async () => {
      const user = await start();
      await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
      vi.mocked(terminateRun).mockResolvedValue({ terminated: false, outcome: 'over', message: 'This run is over.' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(await screen.findByRole('alert')).toHaveTextContent('This run is over.');
      expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();
    });

    it('says why nothing was stopped, and goes on showing the run', async () => {
      const user = await start();
      vi.mocked(terminateRun).mockResolvedValue({ terminated: false, outcome: 'over', message: 'Run already finished' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(await screen.findByRole('alert')).toHaveTextContent('Run already finished');
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();

      await tell({ type: 'done', response: 'Finished.' });
      expect(screen.getByText('Finished.')).toBeInTheDocument();
    });

    it('believes the last event, also when that is a question', async () => {
      const user = await start();
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'not_yet', message: 'Cancellation requested.' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();
      await tell({ type: 'interrupt', interrupt_prompt: 'Which year?', notification_channel: 'chat' });
      expect(screen.getByLabelText('Your answer')).toBeInTheDocument();
    });

    it('shows that the run was stopped', async () => {
      const user = await start();
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'ended', message: 'Terminated' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      await tell({ type: 'terminated', message: 'Please check the action.' });
      expect(screen.getByText('[stopped]')).toBeInTheDocument();
      expect(screen.getByText('Please check the action.')).toBeInTheDocument();
    });

    it('follows on while the stop of a waiting question is only requested', async () => {
      const user = await start();
      await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'not_yet', message: 'Cancellation requested.' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(await screen.findByText('Cancellation requested.')).toBeInTheDocument();
      expect(screen.queryByText('[stopped]')).not.toBeInTheDocument();
      expect(screen.getByText('Waiting for a reviewer')).toBeInTheDocument();
    });

    it('ends the question that waits for a reviewer', async () => {
      const user = await start();
      await tell({ type: 'interrupt', notification_channel: 'approvals_page', resume_run_id: 'r9' });
      vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'ended', message: 'Terminated' });
      await user.click(screen.getByRole('button', { name: /stop/i }));
      expect(terminateRun).toHaveBeenCalledWith('r9');
      expect(await screen.findByText('[stopped]')).toBeInTheDocument();
      expect(screen.queryByText('Waiting for a reviewer')).not.toBeInTheDocument();
    });
  });
});
