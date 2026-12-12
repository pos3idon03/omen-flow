import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, within, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import { listApprovals, resolveApproval } from '../api/approvals';
import type { Approval } from '../types/approval';

vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));

const approval = (over: Partial<Approval> = {}): Approval => ({
  id: 'a1', workflow_id: 'wf', workflow_name: 'Board memo', thread_id: 't1', node_name: 'writer',
  title: 'Writer wants to send a memo', description: 'To: **board**', status: 'pending',
  operational_role_name: 'Finance', requested_by_name: 'ana', resolved_at: null,
  created_at: '2026-12-01T10:00:00Z', ...over,
});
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
    expect(within(mine).getByText('Writer wants to send a memo')).toBeInTheDocument();
    expect(within(mine).getByText('board')).toBeInTheDocument();
    expect(within(mine).getByText(/Board memo/)).toBeInTheDocument();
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
    expect(await screen.findByText('Writer wants to send a memo')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('passes on the decision and the comment, and loads again', async () => {
    const user = userEvent.setup();
    show();
    await user.type(await screen.findByLabelText(/comment/i), ' Too early ');
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [approval({ status: 'rejected' })] }));
    await user.click(screen.getByRole('button', { name: /^reject/i }));
    expect(resolveApproval).toHaveBeenCalledWith('a1', 'rejected', 'Too early');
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
    await screen.findByText('Writer wants to send a memo');
    vi.mocked(resolveApproval).mockRejectedValue(new Error(reason));
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [] }));
    await user.click(screen.getByRole('button', { name: /^approve/i }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Writer wants to send a memo');
    expect(alert).toHaveTextContent(reason);
  });

  it('shows an approval that is out of date', async () => {
    vi.mocked(listApprovals).mockResolvedValue(lists({ to_give: [], done: [approval({ status: 'superseded' })] }));
    show();
    expect(await screen.findByText('Out of date')).toBeInTheDocument();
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
    expect(screen.getByText('Writer wants to send a memo')).toBeInTheDocument();
    vi.mocked(listApprovals).mockRejectedValue(new Error('offline'));
    await act(async () => vi.advanceTimersByTimeAsync(15_000));
    expect(listApprovals).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Writer wants to send a memo')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
