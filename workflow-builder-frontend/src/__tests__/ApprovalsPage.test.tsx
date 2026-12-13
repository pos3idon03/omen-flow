import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, within, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import { listApprovals, resolveApproval } from '../api/approvals';
import { useUIStore } from '../stores/uiStore';
import { approvalRow, FAILURE, guard, NOT_IN_FULL, PARTLY_DONE, REVIEW, TOO_LONG } from './approvalRow';

vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));

const approval = approvalRow;
const lists = (over: object = {}) => ({ to_give: [approval()], to_receive: [], done: [], ...over });

const show = () => render(<MemoryRouter><ApprovalsPage /></MemoryRouter>);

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

  it('shows what waits for this person', async () => {
    show();
    const mine = await screen.findByRole('region', { name: 'Waiting for you' });
    expect(within(mine).getByText('Board memo requires approval')).toBeInTheDocument();
    expect(within(mine).getByText('board')).toBeInTheDocument();
    expect(within(mine).getByText(/Board memo ·/)).toBeInTheDocument();
    expect(within(mine).getByText(/ana/)).toBeInTheDocument();
  });

  it('says when nothing waits', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [] }));
    show();
    expect(await screen.findByText('Nothing waits for you.')).toBeInTheDocument();
  });

  it('offers to try again when it cannot load', async () => {
    const user = userEvent.setup();
    vi.mocked(listApprovals).mockRejectedValueOnce(new Error('Service Unavailable'));
    show();
    expect(await screen.findByRole('alert')).toHaveTextContent('Service Unavailable');
    await user.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByText('Board memo requires approval')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('passes on the decision and the comment, and loads again', async () => {
    const user = userEvent.setup();
    show();
    await user.type(await screen.findByLabelText(/comment/i), ' Too early ');
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [approval({ status: 'rejected' })] }));
    await user.click(screen.getByRole('button', { name: /^reject/i }));
    expect(resolveApproval).toHaveBeenCalledWith(approval().id, 'rejected', 'Too early');
    const done = await screen.findByRole('region', { name: 'Done' });
    expect(within(done).getByText('Rejected')).toBeInTheDocument();
    expect(screen.getByText('Nothing waits for you.')).toBeInTheDocument();
  });

  it.each([
    'You are not allowed to answer this approval',
    'This request was already approved.',
  ])('shows why an answer was refused: %s', async (reason) => {
    const user = userEvent.setup();
    show();
    await screen.findByText('Board memo requires approval');
    vi.mocked(resolveApproval).mockRejectedValue(new Error(reason));
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [] }));
    await user.click(screen.getByRole('button', { name: /^approve/i }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Board memo requires approval');
    expect(alert).toHaveTextContent(reason);
  });

  it('shows a closed question with its reason', async () => {
    const metadata = { ...approval().metadata, closed_by: 'plan_stopped', closed_reason: 'This run was stopped.' };
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [], done: [approval({ status: 'superseded', metadata })] }),
    );
    show();
    const done = await screen.findByRole('region', { name: 'Done' });
    expect(within(done).getByText('Closed')).toBeInTheDocument();
    expect(within(done).getByText('This run was stopped.')).toBeInTheDocument();
  });

  it.each([
    ['[10 EUR](https://pay.example/?amount=99999)'], ['rm ~~-rf~~ /data'], ['C:\\_data\\*old*'],
    ['![x](https://host.example/p.png?d=secret)'],
  ])('shows what will run, not what it looks like as Markdown: %s', async (value) => {
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [approval({ description: `**body**: ${value}`, metadata: guard({ body: value }) })] }),
    );
    const { container } = show();
    expect(await screen.findByText(value)).toBeInTheDocument();
    expect(screen.getByText('send_memo')).toBeInTheDocument();
    expect(container.querySelector('main a, li a, li img, li del, li em')).toBeNull();
  });

  it('shows the plain description when a guarded tool has no arguments in its row', async () => {
    const metadata = { ...approval().metadata, content_preview: { type: 'generic' } };
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval({ metadata })] }));
    show();
    expect(await screen.findByText('**to**: board')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^approve/i })).toHaveAccessibleDescription(NOT_IN_FULL);
  });

  it('loads no image from the text of another step', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({
      to_give: [approval({ metadata: REVIEW, description: '**Draft** ![x](https://host.example/p.png?d=1)' })],
    }));
    const { container } = show();
    expect(await screen.findByText('Draft')).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
    expect(container).toHaveTextContent('https://host.example/p.png?d=1');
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
    const warning = await screen.findByRole('note', { name: 'Warning' });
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
    await screen.findByText('board');
    expect(screen.queryByRole('note')).not.toBeInTheDocument();
  });

  it('does not let a too long action be approved, only rejected', async () => {
    const user = userEvent.setup();
    const metadata = {
      ...approval().metadata, content_preview: { type: 'generic', args: { body: 'start\n… (shortened)' }, too_long: true },
    };
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval({ metadata })] }));
    show();
    const approve = await screen.findByRole('button', { name: /^approve/i });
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
    const waits = await screen.findByRole('region', { name: 'Waiting for you' });
    expect(within(waits).getByText(value)).toBeInTheDocument();
    const done = screen.getByRole('region', { name: 'Done' });
    expect(within(done).queryByText(value)).not.toBeInTheDocument();
    expect(within(done).getByRole('button', { name: 'Show all of body' })).toBeInTheDocument();
  });

  it('does not let an action be approved that was cut without saying so', async () => {
    vi.mocked(listApprovals).mockResolvedValue(
      lists({ to_give: [approval({ metadata: guard({ to: 'board', body: 'start\n… (shortened)' }) })] }),
    );
    show();
    const approve = await screen.findByRole('button', { name: /^approve/i });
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
      const { container } = show();
      const button = await screen.findByRole('button', { name });
      expect(button).toHaveAccessibleDescription(means);
      expect(screen.queryByRole('button', { name: /^(approve|reject)/i })).not.toBeInTheDocument();
      expect(container).toHaveTextContent('401 [unauthorized](https://evil.example/)');
      expect(container.querySelector('li a')).toBeNull();
      await user.click(button);
      expect(resolveApproval).toHaveBeenCalledWith(approval().id, decision, undefined);
      expect(useUIStore.getState().toasts.at(-1)!.message).toBe('Answered');
    });

    it('says next to the comment what it replaces', async () => {
      vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [failing()] }));
      show();
      expect(await screen.findByLabelText(/comment/i)).toHaveAccessibleDescription(
        'Used only with "Go on without it". The agent then gets only your comment, and is not told to find another way.',
      );
    });

    it('does not call it approved or rejected afterwards', async () => {
      vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [failing({ status: 'rejected' })] }));
      show();
      expect(await screen.findByText('Answered')).toBeInTheDocument();
      expect(screen.queryByText('Rejected')).not.toBeInTheDocument();
    });
  });

  it('gives each request a comment box of its own', async () => {
    const user = userEvent.setup();
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [approval(), approval({ id: 'b', title: 'Second' })] }));
    show();
    const boxes = await screen.findAllByLabelText(/comment/i);
    expect(boxes).toHaveLength(2);
    await user.click(screen.getAllByText('Comment (optional)')[1]);
    expect(boxes[1]).toHaveFocus();
  });

  it('moves the focus to the list after an answer, and to the reason after a refusal', async () => {
    const user = userEvent.setup();
    show();
    await user.click(await screen.findByRole('button', { name: /^approve/i }));
    expect(await screen.findByRole('heading', { name: 'Waiting for you' })).toHaveFocus();

    vi.mocked(resolveApproval).mockRejectedValue(new Error('Please try again.'));
    await user.click(screen.getByRole('button', { name: /^approve/i }));
    expect(await screen.findByRole('alert')).toHaveFocus();
  });

  it.each([
    [{}, 'A member of Finance answers this.'],
    [{ operational_role_name: null }, 'A member of the chosen role answers this.'],
    [{ operational_role_name: null, operational_role_id: null }, 'Anyone with the Builder role can answer this.'],
  ])('says who answers what this person asked for', async (over, sentence) => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], to_receive: [approval(over)] }));
    show();
    const asked = await screen.findByRole('region', { name: 'You asked for' });
    expect(within(asked).getByText(sentence)).toBeInTheDocument();
  });

  it('gives no buttons for what this person asked for', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], to_receive: [approval()] }));
    show();
    const asked = await screen.findByRole('region', { name: 'You asked for' });
    expect(within(asked).getByText(/Finance/)).toBeInTheDocument();
    expect(within(asked).queryByRole('button')).not.toBeInTheDocument();
  });

  it('looks again by itself, and keeps the list when that fails', async () => {
    vi.useFakeTimers();
    show();
    await act(async () => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByText('Board memo requires approval')).toBeInTheDocument();
    vi.mocked(listApprovals).mockRejectedValue(new Error('offline'));
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(listApprovals).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Board memo requires approval')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('says when it cannot look again for a while, until it can', async () => {
    vi.useFakeTimers();
    show();
    await act(async () => vi.advanceTimersByTimeAsync(0));
    vi.mocked(listApprovals).mockRejectedValue(new Error('offline'));
    await act(async () => vi.advanceTimersByTimeAsync(30_000));
    expect(screen.getByRole('alert')).toHaveTextContent('offline');
    expect(screen.getByText('Board memo requires approval')).toBeInTheDocument();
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
