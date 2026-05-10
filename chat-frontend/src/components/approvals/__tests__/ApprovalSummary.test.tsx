import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import ApprovalSummary from '../ApprovalSummary';
import { fetchApprovalsCategorised } from '../../../api/approvals';

function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString();
}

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
    ],
    to_receive: [
      {
        id: 'a2',
        workflow_id: 'wf-2',
        workflow_name: 'Report',
        thread_id: 't2',
        node_name: 'agent',
        title: 'Report Pending',
        description: '',
        status: 'pending',
        created_at: '2026-03-10T09:00:00Z',
      },
    ],
    done: [],
  }),
  resolveApproval: vi.fn(),
}));

function renderWithRouter() {
  return render(
    <MemoryRouter>
      <ApprovalSummary />
    </MemoryRouter>,
  );
}

describe('ApprovalSummary', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders the Approvals heading', () => {
    renderWithRouter();
    expect(screen.getByText('Approvals')).toBeInTheDocument();
  });

  it('renders all four section headers', () => {
    renderWithRouter();
    expect(screen.getByText('To Give')).toBeInTheDocument();
    expect(screen.getByText('To Receive')).toBeInTheDocument();
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.getByText('Rejected')).toBeInTheDocument();
  });

  it('renders "View all" link', () => {
    renderWithRouter();
    expect(screen.getByText('View all')).toBeInTheDocument();
  });

  it('starts with all sections collapsed', () => {
    renderWithRouter();
    expect(screen.queryByTestId('section-content-toGive')).not.toBeInTheDocument();
    expect(screen.queryByTestId('section-content-toReceive')).not.toBeInTheDocument();
    expect(screen.queryByTestId('section-content-approved')).not.toBeInTheDocument();
    expect(screen.queryByTestId('section-content-rejected')).not.toBeInTheDocument();
  });

  it('expands a section when its header is clicked', async () => {
    const user = userEvent.setup();
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-toGive')).toBeInTheDocument();
    });

    await user.click(screen.getByTestId('section-header-toGive'));
    expect(screen.getByTestId('section-content-toGive')).toBeInTheDocument();
  });

  it('shows approval cards when a section is expanded', async () => {
    const user = userEvent.setup();
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-toGive')).toBeInTheDocument();
    });

    await user.click(screen.getByTestId('section-header-toGive'));
    await waitFor(() => {
      expect(screen.getByText('Approve Invoice')).toBeInTheDocument();
    });
  });

  it('closes the previously open section when another is opened', async () => {
    const user = userEvent.setup();
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-toGive')).toBeInTheDocument();
    });

    await user.click(screen.getByTestId('section-header-toGive'));
    expect(screen.getByTestId('section-content-toGive')).toBeInTheDocument();

    await user.click(screen.getByTestId('section-header-toReceive'));
    expect(screen.queryByTestId('section-content-toGive')).not.toBeInTheDocument();
    expect(screen.getByTestId('section-content-toReceive')).toBeInTheDocument();
  });

  it('closes a section when its header is clicked again', async () => {
    const user = userEvent.setup();
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-toGive')).toBeInTheDocument();
    });

    await user.click(screen.getByTestId('section-header-toGive'));
    expect(screen.getByTestId('section-content-toGive')).toBeInTheDocument();

    await user.click(screen.getByTestId('section-header-toGive'));
    expect(screen.queryByTestId('section-content-toGive')).not.toBeInTheDocument();
  });

  it('filters Approved section to last 7 days only', async () => {
    const recentDate = daysAgo(2);
    const oldDate = daysAgo(10);

    vi.mocked(fetchApprovalsCategorised).mockResolvedValueOnce({
      to_give: [],
      to_receive: [],
      done: [
        {
          id: 'recent-approved',
          workflow_id: 'wf-1',
          workflow_name: 'WF',
          thread_id: 't1',
          node_name: 'agent',
          title: 'Recent Approved',
          description: '',
          status: 'approved',
          resolved_at: recentDate,
          created_at: recentDate,
        },
        {
          id: 'old-approved',
          workflow_id: 'wf-1',
          workflow_name: 'WF',
          thread_id: 't2',
          node_name: 'agent',
          title: 'Old Approved',
          description: '',
          status: 'approved',
          resolved_at: oldDate,
          created_at: oldDate,
        },
      ],
    });

    const user = userEvent.setup();
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-approved')).toBeInTheDocument();
    });

    await user.click(screen.getByTestId('section-header-approved'));
    await waitFor(() => {
      expect(screen.getByText('Recent Approved')).toBeInTheDocument();
    });
    expect(screen.queryByText('Old Approved')).not.toBeInTheDocument();
  });

  it('filters Rejected section to last 7 days only', async () => {
    const recentDate = daysAgo(1);
    const oldDate = daysAgo(14);

    vi.mocked(fetchApprovalsCategorised).mockResolvedValueOnce({
      to_give: [],
      to_receive: [],
      done: [
        {
          id: 'recent-rejected',
          workflow_id: 'wf-1',
          workflow_name: 'WF',
          thread_id: 't1',
          node_name: 'agent',
          title: 'Recent Rejected',
          description: '',
          status: 'rejected',
          resolved_at: recentDate,
          created_at: recentDate,
        },
        {
          id: 'old-rejected',
          workflow_id: 'wf-1',
          workflow_name: 'WF',
          thread_id: 't2',
          node_name: 'agent',
          title: 'Old Rejected',
          description: '',
          status: 'rejected',
          resolved_at: oldDate,
          created_at: oldDate,
        },
      ],
    });

    const user = userEvent.setup();
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-rejected')).toBeInTheDocument();
    });

    await user.click(screen.getByTestId('section-header-rejected'));
    await waitFor(() => {
      expect(screen.getByText('Recent Rejected')).toBeInTheDocument();
    });
    expect(screen.queryByText('Old Rejected')).not.toBeInTheDocument();
  });

  it('polls approvals periodically', async () => {
    vi.useFakeTimers();
    renderWithRouter();
    await Promise.resolve();
    expect(fetchApprovalsCategorised).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(30_000);
    await Promise.resolve();
    expect(fetchApprovalsCategorised).toHaveBeenCalledTimes(2);
  });

  it('renders section icons in each header', async () => {
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-toGive')).toBeInTheDocument();
    });
    const headers = ['toGive', 'toReceive', 'approved', 'rejected'];
    for (const key of headers) {
      const header = screen.getByTestId(`section-header-${key}`);
      const svgs = header.querySelectorAll('svg');
      expect(svgs.length).toBeGreaterThanOrEqual(2);
    }
  });

  it('renders count as a styled pill badge', async () => {
    renderWithRouter();
    await waitFor(() => {
      expect(screen.getByTestId('section-header-toGive')).toBeInTheDocument();
    });
    const header = screen.getByTestId('section-header-toGive');
    const pill = header.querySelector('.rounded-full');
    expect(pill).toBeInTheDocument();
    expect(pill?.textContent?.trim()).toMatch(/^\d+$/);
  });

  it('applies hover shadow classes to section headers', () => {
    renderWithRouter();
    const header = screen.getByTestId('section-header-toGive');
    expect(header.className).toContain('hover:shadow-md');
  });

  it('refetches approvals on focus and visible tab changes', async () => {
    renderWithRouter();
    await Promise.resolve();
    expect(fetchApprovalsCategorised).toHaveBeenCalledTimes(1);

    window.dispatchEvent(new Event('focus'));
    await Promise.resolve();
    expect(fetchApprovalsCategorised).toHaveBeenCalledTimes(2);

    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      value: 'visible',
    });
    document.dispatchEvent(new Event('visibilitychange'));
    await Promise.resolve();
    expect(fetchApprovalsCategorised).toHaveBeenCalledTimes(3);
  });
});
