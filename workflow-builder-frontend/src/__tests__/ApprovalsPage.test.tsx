import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, within, act, fireEvent, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import { listApprovals, resolveApproval } from '../api/approvals';
import { useUIStore } from '../stores/uiStore';
import { approvalRow, FAILURE, guard, NOT_IN_FULL, PARTLY_DONE, REVIEW, TIMED_OUT, TOO_LONG } from './approvalRow';

vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));

const approval = approvalRow;
const lists = (over: object = {}) => ({ to_give: [approval()], to_receive: [], done: [], ...over });

const show = () => render(<MemoryRouter><ApprovalsPage /></MemoryRouter>);
const column = (name: string) => screen.findByRole('region', { name });
/** Opens the first request of a column, and gives its dialog. */
const open = async (name = 'To Give') => {
  await userEvent.click(within(await column(name)).getAllByRole('button', { name: /^(Open|View) / })[0]);
  return screen.getByRole('dialog');
};
const isTold = (message: string) => expect(useUIStore.getState().toasts.at(-1)!.message).toBe(message);

describe('ApprovalsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listApprovals).mockResolvedValue(lists());
    vi.mocked(resolveApproval).mockResolvedValue(approval({ status: 'approved' }));
  });
  afterEach(() => vi.useRealTimers());

  it('shows that it loads', () => {
    vi.mocked(listApprovals).mockReturnValue(new Promise(() => {}));
    show();
    expect(screen.getByRole('status')).toHaveTextContent('Loading approvals');
  });

  it('sorts the requests into columns, each with its number', async () => {
    const done = [
      approval({ id: 'b', status: 'approved' }), approval({ id: 'c', status: 'rejected' }),
      approval({ id: 'd', status: 'rejected' }), approval({ id: 'e', status: 'superseded' }),
      approval({ id: 'f', ...TIMED_OUT }),
    ];
    vi.mocked(listApprovals).mockResolvedValue(lists({ done }));
    show();
    await column('To Give');
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'To Give (1)', 'To Receive (0)', 'Approved (1)', 'Rejected (2)', 'Expired (2)',
    ]);
    expect(within(await column('Rejected')).getAllByText('Rejected', { selector: 'li *' })).toHaveLength(2);
  });

  it('shows on a card who asks for what, and the rest in the dialog', async () => {
    show();
    const card = within(await column('To Give')).getByRole('listitem');
    for (const text of ['Writer', 'Pending', 'Send Memo', 'Board memo', 'From: ana', 'To: Finance']) {
      expect(within(card).getByText(text)).toBeInTheDocument();
    }
    const dialog = await open();
    expect(dialog).toHaveAccessibleName('Board memo requires approval');
    expect(dialog).toHaveFocus();
    expect(within(dialog).getByText('board')).toBeInTheDocument();
    for (const fact of ['Agent: Writer', 'Workflow: Board memo', 'Fromana · ana@example.com', 'ToFinance']) {
      expect(dialog).toHaveTextContent(fact);
    }
    expect(within(dialog).getAllByText('Finance')).toHaveLength(1);
    expect(within(dialog).getByText('Write the memo')).toBeInTheDocument();
  });

  it('says when nothing waits', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [] }));
    show();
    expect(await screen.findByText('Nothing waits for you.')).toBeInTheDocument();
  });

  it('pages a long column, and stays on its page when the list is read again', async () => {
    const rows = (count: number) => Array.from({ length: count }, (_, i) =>
      approval({ id: `r${i}`, metadata: { ...approval().metadata, agent_name: `Agent ${i + 1}` } }));
    vi.useFakeTimers();
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: rows(6) }));
    show();
    await act(async () => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText('Agent 4')).toBeInTheDocument();
    expect(screen.queryByText('Agent 5')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous page of To Give' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: 'Next page of To Give' }));
    expect(screen.getByText('Page 2 / 2')).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(screen.getByText('Agent 5')).toBeInTheDocument();
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: rows(2) }));
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(screen.getByText('Agent 1')).toBeInTheDocument();
  });

  it('offers to try again when it cannot load', async () => {
    const user = userEvent.setup();
    vi.mocked(listApprovals).mockRejectedValueOnce(new Error('Service Unavailable'));
    show();
    expect(await screen.findByRole('alert')).toHaveTextContent('Service Unavailable');
    await user.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByText('Send Memo')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('passes on the decision and the comment, and loads again', async () => {
    const user = userEvent.setup();
    show();
    await open();
    await user.type(screen.getByLabelText(/comment/i), ' Too early ');
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [approval({ status: 'rejected' })] }));
    await user.click(screen.getByRole('button', { name: /^reject/i }));
    expect(resolveApproval).toHaveBeenCalledWith(approval().id, 'rejected', 'Too early');
    expect(await screen.findByRole('heading', { name: 'Rejected (1)' })).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    isTold('Rejected');
    expect(screen.getByText('Nothing waits for you.')).toBeInTheDocument();
  });

  it.each([
    'You are not allowed to answer this approval',
    'This request was already approved.',
  ])('shows why an answer was refused: %s', async (reason) => {
    const user = userEvent.setup();
    show();
    const dialog = await open();
    await user.type(screen.getByLabelText(/comment/i), 'Fine');
    vi.mocked(resolveApproval).mockRejectedValue(new Error(reason));
    await user.click(screen.getByRole('button', { name: /^approve/i }));
    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent(reason);
    expect(alert).toHaveFocus();
    expect(screen.getByLabelText(/comment/i)).toHaveValue('Fine');
    expect(listApprovals).toHaveBeenCalledTimes(2);
  });

  it('shows why an answer was refused also when the dialog was closed in the meantime', async () => {
    const user = userEvent.setup();
    show();
    await open();
    let refuse!: (reason: Error) => void;
    vi.mocked(resolveApproval).mockReturnValue(new Promise((_, reject) => { refuse = reject; }));
    await user.click(screen.getByRole('button', { name: /^approve/i }));
    await user.click(screen.getByRole('button', { name: 'Close' }));
    await act(async () => refuse(new Error('Please try again.')));
    isTold('Board memo requires approval: Please try again.');
  });

  it.each([
    ['approved', approval().metadata, 'This was approved.'],
    ['rejected', FAILURE, 'This was answered.'],
    ['rejected', { ...approval().metadata, resolved_via: 'expired' }, 'No answer in time.'],
    ['superseded', { ...approval().metadata, closed_by: 'new_pause' }, 'The question was replaced by a newer one.'],
  ] as const)('says it in the open dialog when somebody else was first: %s', async (status, metadata, sentence) => {
    const user = userEvent.setup();
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval({ metadata })] }));
    show();
    const dialog = await open();
    vi.mocked(resolveApproval).mockRejectedValue(new Error('Too late.'));
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [approval({ status, metadata })] }));
    await user.click(within(dialog).getAllByRole('button', { name: /^(approve|try again)/i })[0]);
    expect(await within(dialog).findByText(sentence)).toBeInTheDocument();
    expect(within(dialog).queryByLabelText(/comment/i)).not.toBeInTheDocument();
    expect(within(dialog).getByRole('alert')).toHaveFocus();
    // The card that opened it is in another column.
    await user.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.getByRole('heading', { name: 'To Give (0)' })).toHaveFocus();
  });

  it('shows a closed question with its reason', async () => {
    const metadata = { ...approval().metadata, closed_by: 'plan_stopped', closed_reason: 'This run was stopped.' };
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [], done: [approval({ status: 'superseded', metadata })] }),
    );
    show();
    const card = within(await column('Expired')).getByRole('listitem');
    expect(within(card).getByText('Expired')).toBeInTheDocument();
    expect(within(card).getByText('This run was stopped.')).toBeInTheDocument();
    expect(await open('Expired')).toHaveTextContent('This run was stopped.');
  });

  it('shows a request without an answer in time as expired, among the closed ones in the order of the server', async () => {
    const older = approval({ id: 'b', status: 'superseded', metadata: { ...REVIEW, closed_by: 'plan_ended' } });
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [approval(TIMED_OUT), older] }));
    show();
    const [card, second] = within(await column('Expired')).getAllByRole('listitem');
    expect(within(card).getByText('Expired')).toBeInTheDocument();
    expect(within(card).getByText('No answer in time.')).toBeInTheDocument();
    expect(card).not.toHaveTextContent(/rejected/i);
    expect(second).toHaveTextContent('The run has ended.');
    const dialog = await open('Expired');
    expect(within(dialog).getByRole('status')).toHaveTextContent('No answer in time.');
    expect(dialog).not.toHaveTextContent(/rejected/i);
  });

  it('says until when a waiting request can be answered, only when it has a limit', async () => {
    const expires_at = '2999-03-16T15:30:00';
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [approval({ expires_at })], to_receive: [approval({ id: 'b', expires_at: null })] }),
    );
    show();
    expect(within(await column('To Give')).getByRole('listitem')).toHaveTextContent(/Expires Mar 16, 2999, 3:30\sPM/);
    expect(await column('To Receive')).not.toHaveTextContent('Expires');
    expect(await open()).toHaveTextContent(
      /Expires Mar 16, 2999, 3:30\sPM\. Without an answer by then it counts as rejected\./,
    );
  });

  it.each([
    ['[10 EUR](https://pay.example/?amount=99999)'], ['rm ~~-rf~~ /data'], ['C:\\_data\\*old*'],
    ['![x](https://host.example/p.png?d=secret)'],
  ])('shows what will run, not what it looks like as Markdown: %s', async (value) => {
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [approval({ description: `**body**: ${value}`, metadata: guard({ body: value }) })] }),
    );
    show();
    const dialog = await open();
    expect(within(dialog).getByText(value)).toBeInTheDocument();
    expect(within(dialog).getByText('send_memo')).toBeInTheDocument();
    expect(dialog.querySelector('a:not([href^="mailto:"]), img, del, em')).toBeNull();
  });

  it('shows the plain description when a guarded tool has no arguments in its row', async () => {
    const metadata = { ...approval().metadata, content_preview: { type: 'generic' } };
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval({ metadata })] }));
    show();
    await open();
    expect(screen.getByText('**to**: board')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^approve/i })).toHaveAccessibleDescription(NOT_IN_FULL);
  });

  it('loads no image from the text of another step', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({
      to_give: [approval({ metadata: REVIEW, description: '**Draft** ![x](https://host.example/p.png?d=1)' })],
    }));
    show();
    const dialog = await open();
    expect(within(dialog).getByText('Draft').tagName).toBe('STRONG');
    expect(dialog.querySelector('img')).toBeNull();
    expect(dialog).toHaveTextContent('https://host.example/p.png?d=1');
  });

  it.each([
    ['a guarded tool', approval().metadata],
    ['another step', REVIEW],
  ])('shows the warning of a repeated action above the request: %s', async (_kind, metadata) => {
    const note = PARTLY_DONE;
    vi.mocked(listApprovals).mockResolvedValue(lists({
      to_give: [approval({ metadata: { ...metadata, note }, description: `${note}\n\nThe board` })],
    }));
    show();
    await open();
    const warning = screen.getByRole('note', { name: 'Warning' });
    expect(warning).toHaveTextContent(note);
    expect(screen.getAllByText(note)).toHaveLength(1);
    const request = screen.getByText(metadata === REVIEW ? 'The board' : 'board');
    expect(warning.compareDocumentPosition(request) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('shows no warning when the row has none, also when its description sounds like one', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({
      to_give: [approval({ description: 'It may already be partly done.' })],
    }));
    show();
    within(await open()).getByText('board');
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
  });

  it('does not let a too long action be approved, only rejected', async () => {
    const user = userEvent.setup();
    const metadata = {
      ...approval().metadata, content_preview: { type: 'generic', args: { body: 'start\n… (shortened)' }, too_long: true },
    };
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval({ metadata })] }));
    show();
    await open();
    const approve = screen.getByRole('button', { name: /^approve/i });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription(TOO_LONG);
    await user.click(screen.getByRole('button', { name: /^reject/i }));
    expect(resolveApproval).toHaveBeenCalledWith(approval().id, 'rejected', undefined);
  });

  it('shows a long value in full where it is decided, and shortened in the list of finished ones', async () => {
    const value = `${'x'.repeat(40_000)} end`;
    const metadata = guard({ body: value });
    vi.mocked(listApprovals).mockResolvedValue(lists({
      to_give: [approval({ metadata })], done: [approval({ id: 'b', status: 'approved', metadata })],
    }));
    show();
    expect(within(await open()).getByText(value)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    const done = await open('Approved');
    expect(within(done).queryByText(value)).not.toBeInTheDocument();
    expect(within(done).getByRole('button', { name: 'Show all of body' })).toBeInTheDocument();
  });

  it('does not let an action be approved that was cut without saying so', async () => {
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [approval({ metadata: guard({ to: 'board', body: 'start\n… (shortened)' }) })] }),
    );
    show();
    await open();
    const approve = screen.getByRole('button', { name: /^approve/i });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription(NOT_IN_FULL);
    expect(screen.getByRole('button', { name: /^reject/i })).toBeEnabled();
  });

  describe('a question about a failing tool', () => {
    const failing = (over: object = {}) =>
      approval({ metadata: FAILURE, description: FAILURE!.failure as string, ...over });

    it.each([
      ['Try again', 'approved', /may try the tool again.*reviewer is asked again/],
      ['Go on without it', 'rejected', /told to find another way/],
    ])('names the buttons for what they do: %s', async (name, decision, means) => {
      const user = userEvent.setup();
      vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [failing()] }));
      show();
      const dialog = await open();
      const button = screen.getByRole('button', { name });
      expect(button).toHaveAccessibleDescription(means);
      expect(screen.queryByRole('button', { name: /^(approve|reject)/i })).not.toBeInTheDocument();
      expect(dialog).toHaveTextContent('401 [unauthorized](https://evil.example/)');
      expect(dialog.querySelector('a:not([href^="mailto:"])')).toBeNull();
      await user.click(button);
      expect(resolveApproval).toHaveBeenCalledWith(approval().id, decision, undefined);
      isTold('Answered');
    });

    it('says next to the comment what it replaces', async () => {
      vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [failing()] }));
      show();
      await open();
      expect(screen.getByLabelText(/comment/i)).toHaveAccessibleDescription(
        'Used only with "Go on without it". The agent then gets only your comment, and is not told to find another way.',
      );
    });

    it('does not call it approved or rejected afterwards', async () => {
      vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [failing({ status: 'rejected' })] }));
      show();
      const card = within(await column('Rejected')).getByRole('listitem');
      expect(card).toHaveTextContent('Answered');
      expect(card).not.toHaveTextContent('Rejected');
      expect(await open('Rejected')).toHaveTextContent('This was answered.');
    });
  });

  it('keeps the comment while the list is read again, and does not give it to another request', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval(), approval({ id: 'b', title: 'Second' })] }));
    show();
    const mine = await column('To Give');
    await user.click(within(mine).getByRole('button', { name: 'Open Board memo requires approval' }));
    await user.type(screen.getByLabelText(/comment/i), 'Fine');
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(vi.mocked(listApprovals).mock.calls.length).toBeGreaterThan(1);
    expect(screen.getByLabelText(/comment/i)).toHaveValue('Fine');
    await user.click(screen.getByRole('button', { name: 'Close' }));
    await user.click(within(mine).getByRole('button', { name: 'Open Second' }));
    expect(screen.getByLabelText(/comment/i)).toHaveValue('');
  });

  it('moves the focus to the list after an answer, and back to the card without one', async () => {
    const user = userEvent.setup();
    show();
    await open();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Open/ })).toHaveFocus();

    await open();
    await user.click(screen.getByRole('button', { name: /^approve/i }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'To Give (1)' })).toHaveFocus());
  });

  it.each([
    [{}, 'A member of Finance answers this.'],
    [{ operational_role_name: null }, 'A member of the chosen role answers this.'],
    [{ operational_role_name: null, operational_role_id: null }, 'Anyone with the Builder role can answer this.'],
  ])('says who answers what this person asked for', async (over, sentence) => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], to_receive: [approval(over)] }));
    show();
    expect(within(await open('To Receive')).getByText(sentence)).toBeInTheDocument();
  });

  it('gives no buttons for what this person asked for', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], to_receive: [approval()] }));
    show();
    const asked = await open('To Receive');
    expect(within(asked).getAllByRole('button').map((b) => b.getAttribute('aria-label'))).toEqual(['Close']);
    expect(within(asked).queryByLabelText(/comment/i)).not.toBeInTheDocument();
  });

  it('looks again by itself, and keeps the list when that fails', async () => {
    vi.useFakeTimers();
    show();
    await act(async () => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText('Send Memo')).toBeInTheDocument();
    vi.mocked(listApprovals).mockRejectedValue(new Error('offline'));
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(listApprovals).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Send Memo')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says when it cannot look again for a while, until it can', async () => {
    vi.useFakeTimers();
    show();
    await act(async () => vi.advanceTimersByTimeAsync(0));
    vi.mocked(listApprovals).mockRejectedValue(new Error('offline'));
    await act(async () => vi.advanceTimersByTimeAsync(30_000));
    expect(screen.getByRole('alert')).toHaveTextContent('This list may be out of date. offline');
    expect(screen.getByText('Send Memo')).toBeInTheDocument();
    vi.mocked(listApprovals).mockResolvedValue(lists());
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('forgets an old load error when a quiet refresh works', async () => {
    vi.useFakeTimers();
    vi.mocked(listApprovals).mockRejectedValueOnce(new Error('Service Unavailable'));
    show();
    await act(async () => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByRole('alert')).toBeInTheDocument();
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
