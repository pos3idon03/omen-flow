import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ApprovalGrid from '../ApprovalGrid';
import { fetchApprovalsCategorised } from '../../../api/approvals';

vi.mock('../../../api/approvals', () => ({
  fetchApprovalsCategorised: vi.fn().mockResolvedValue({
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
  });

  it('renders all four category titles after loading', async () => {
    render(<ApprovalGrid />);
    await waitFor(() => {
      expect(screen.getAllByText('To Give').length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.getAllByText('To Receive').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Approved').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Rejected').length).toBeGreaterThanOrEqual(1);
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

  it('uses a horizontally scrollable container for category panels', async () => {
    const { container } = render(<ApprovalGrid />);
    await waitFor(() => {
      expect(screen.getAllByText('To Give').length).toBeGreaterThanOrEqual(1);
    });
    const scrollContainer = container.querySelector('.overflow-x-auto');
    expect(scrollContainer).toBeTruthy();
    const innerFlex = scrollContainer?.querySelector('.flex');
    expect(innerFlex).toBeTruthy();
    expect(innerFlex?.children.length).toBe(4);
  });

  it('polls and refetches on focus/visibility', async () => {
    vi.useFakeTimers();
    render(<ApprovalGrid />);
    await Promise.resolve();
    const initialCalls = vi.mocked(fetchApprovalsCategorised).mock.calls.length;
    expect(initialCalls).toBeGreaterThan(0);

    await vi.advanceTimersByTimeAsync(30_000);
    await Promise.resolve();
    const afterPollCalls = vi.mocked(fetchApprovalsCategorised).mock.calls.length;
    expect(afterPollCalls).toBeGreaterThan(initialCalls);

    window.dispatchEvent(new Event('focus'));
    await Promise.resolve();
    const afterFocusCalls = vi.mocked(fetchApprovalsCategorised).mock.calls.length;
    expect(afterFocusCalls).toBeGreaterThan(afterPollCalls);

    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      value: 'visible',
    });
    document.dispatchEvent(new Event('visibilitychange'));
    await Promise.resolve();
    const afterVisibilityCalls = vi.mocked(fetchApprovalsCategorised).mock.calls.length;
    expect(afterVisibilityCalls).toBeGreaterThan(afterFocusCalls);
  });
});
