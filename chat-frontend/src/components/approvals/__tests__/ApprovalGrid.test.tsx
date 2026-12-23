import React from 'react';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ApprovalGrid from '../ApprovalGrid';
import { listApprovals } from '../../../api/approvals';
import { approvalRow, TIMED_OUT } from '../../../__tests__/approvalRow';
import { useUIStore } from '../../../stores/uiStore';

vi.mock('../../../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({
    to_give: [
      {
        id: 'a1',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't1',
        node_name: 'agent',
        title: 'Approve Invoice',
        description: '',
        status: 'pending',
        created_at: '2026-03-10T09:00:00Z',
      },
      {
        id: 'a3',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't3',
        node_name: 'agent',
        title: 'Approve Invoice 2',
        description: '',
        status: 'pending',
        created_at: '2026-03-10T09:01:00Z',
      },
      {
        id: 'a4',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't4',
        node_name: 'agent',
        title: 'Approve Invoice 3',
        description: '',
        status: 'pending',
        created_at: '2026-03-10T09:02:00Z',
      },
      {
        id: 'a5',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't5',
        node_name: 'agent',
        title: 'Approve Invoice 4',
        description: '',
        status: 'pending',
        created_at: '2026-03-10T09:03:00Z',
      },
      {
        id: 'a6',
        workflow_id: 'wf-1',
        workflow_name: 'Invoice',
        thread_id: 't6',
        node_name: 'agent',
        title: 'Approve Invoice 5',
        description: '',
        status: 'pending',
        created_at: '2026-03-10T09:04:00Z',
      },
    ],
    to_receive: [],
    done: [
      {
        id: 'a2',
        workflow_id: 'wf-2',
        workflow_name: 'HR',
        thread_id: 't2',
        node_name: 'supervisor',
        title: 'Hire Request',
        description: '',
        status: 'approved',
        resolved_at: '2026-03-09T08:00:00Z',
        created_at: '2026-03-08T08:00:00Z',
      },
    ],
  }),
  resolveApproval: vi.fn(),
}));

describe('ApprovalGrid', () => {
  afterEach(() => {
    vi.useRealTimers();
    useUIStore.setState({ isMobile: false });
  });

  it('renders all category titles after loading', async () => {
    render(<ApprovalGrid />);
    await waitFor(() => {
      expect(screen.getAllByText('To Give').length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getAllByText('To Receive').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Approved').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Rejected').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Expired').length).toBeGreaterThanOrEqual(1);
  });

  it('renders real approval cards from API', async () => {
    render(<ApprovalGrid />);
    await waitFor(() => {
      expect(screen.getByText('Approve Invoice')).toBeTruthy();
    });
    expect(screen.getByText('Hire Request')).toBeTruthy();
  });

  it('paginates cards within each section', async () => {
    const user = userEvent.setup();
    render(<ApprovalGrid />);
    await waitFor(() => {
      expect(screen.getByText('Approve Invoice')).toBeTruthy();
    });

    expect(screen.getByText('Page 1 / 2')).toBeTruthy();
    expect(screen.queryByText('Approve Invoice 5')).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText('Page 2 / 2')).toBeTruthy();
    expect(screen.getByText('Approve Invoice 5')).toBeTruthy();
  });

  it('shows a closed question with its reason, and not as rejected', async () => {
    vi.mocked(listApprovals).mockResolvedValueOnce({
      to_give: [], to_receive: [],
      done: [approvalRow({ status: 'superseded', metadata: { ...approvalRow().metadata, closed_by: 'plan_stopped' } })],
    });
    render(<ApprovalGrid />);
    expect(await screen.findByText('The run was stopped.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Expired (1)' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Rejected (0)' })).toBeInTheDocument();
  });

  const EXPIRED_AND_REJECTED = {
    to_give: [], to_receive: [],
    done: [
      approvalRow({ ...TIMED_OUT, id: 'late' }),
      approvalRow({ id: 'no', status: 'rejected' }),
      approvalRow({ id: 'shut', status: 'superseded', metadata: { closed_by: 'new_pause' } }),
    ],
  };

  it('shows what nobody answered in time with the closed questions, in the order of the server', async () => {
    vi.mocked(listApprovals).mockResolvedValueOnce(EXPIRED_AND_REJECTED);
    render(<ApprovalGrid />);
    const expired = (await screen.findByRole('heading', { name: 'Expired (2)' })).parentElement!;
    expect(screen.getByRole('heading', { name: 'Rejected (1)' })).toBeInTheDocument();
    expect(within(expired).getAllByText(/^(No answer in time|The question was replaced)/).map((p) => p.textContent))
      .toEqual(['No answer in time.', 'The question was replaced by a newer one.']);
    expect(within(expired).queryByText('Rejected')).not.toBeInTheDocument();
  });

  it('has the same section on a phone', async () => {
    useUIStore.setState({ isMobile: true });
    vi.mocked(listApprovals).mockResolvedValueOnce(EXPIRED_AND_REJECTED);
    render(<ApprovalGrid />);
    await userEvent.click(await screen.findByRole('button', { name: 'Expired (2)' }));
    expect(screen.getByText('No answer in time.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Rejected (1)' })).toBeInTheDocument();
  });

  it('keeps the list when a refresh fails, and offers to try again', async () => {
    const user = userEvent.setup();
    render(<ApprovalGrid />);
    expect(await screen.findByText('Approve Invoice')).toBeInTheDocument();
    vi.mocked(listApprovals).mockRejectedValueOnce(new Error('Service Unavailable'));
    act(() => void window.dispatchEvent(new Event('focus')));
    expect(await screen.findByRole('alert')).toHaveTextContent('This list may be out of date. Service Unavailable');
    expect(screen.getByText('Approve Invoice')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  });

  it('uses a horizontally scrollable container for category panels', async () => {
    const { container } = render(<ApprovalGrid />);
    await waitFor(() => {
      expect(screen.getAllByText('To Give').length).toBeGreaterThanOrEqual(1);
    });
    const scrollContainer = container.querySelector('.overflow-x-auto');
    expect(scrollContainer).toBeTruthy();
    const innerFlex = scrollContainer?.querySelector('.flex');
    expect(innerFlex).toBeTruthy();
    expect(innerFlex?.children.length).toBe(5);
  });

  it('polls and refetches on focus/visibility', async () => {
    vi.useFakeTimers();
    render(<ApprovalGrid />);
    await Promise.resolve();
    const initialCalls = vi.mocked(listApprovals).mock.calls.length;
    expect(initialCalls).toBeGreaterThan(0);

    await vi.advanceTimersByTimeAsync(30_000);
    await Promise.resolve();
    const afterPollCalls = vi.mocked(listApprovals).mock.calls.length;
    expect(afterPollCalls).toBeGreaterThan(initialCalls);

    window.dispatchEvent(new Event('focus'));
    await Promise.resolve();
    const afterFocusCalls = vi.mocked(listApprovals).mock.calls.length;
    expect(afterFocusCalls).toBeGreaterThan(afterPollCalls);

    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      value: 'visible',
    });
    document.dispatchEvent(new Event('visibilitychange'));
    await Promise.resolve();
    const afterVisibilityCalls = vi.mocked(listApprovals).mock.calls.length;
    expect(afterVisibilityCalls).toBeGreaterThan(afterFocusCalls);
  });
});
