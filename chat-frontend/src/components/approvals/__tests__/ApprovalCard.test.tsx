import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import ApprovalCard from '../ApprovalCard';
import type { Approval } from '../../../types/approval';
import { approvalRow, FAILURE, TIMED_OUT } from '../../../__tests__/approvalRow';

const baseApproval: Approval = {
  id: 'test-1',
  workflow_id: 'wf-1',
  workflow_name: 'Test Workflow',
  thread_id: 't-1',
  node_name: 'agent-1',
  title: 'Test Approval',
  description: 'A test approval description',
  status: 'pending',
  created_at: '2026-03-15T10:00:00Z',
  requested_by_name: 'Jane Smith',
};

describe('ApprovalCard', () => {
  it('renders the approval title', () => {
    render(<ApprovalCard approval={baseApproval} />);
    expect(screen.getByText('Test Approval')).toBeInTheDocument();
  });

  it('renders the title fallback in non-compact mode when no action label', () => {
    render(<ApprovalCard approval={baseApproval} />);
    expect(screen.getByText('Test Approval')).toBeInTheDocument();
  });

  it('hides the title fallback in compact mode', () => {
    render(<ApprovalCard approval={baseApproval} compact />);
    expect(screen.queryByText('Test Approval')).not.toBeInTheDocument();
  });

  it('renders the workflow name', () => {
    render(<ApprovalCard approval={baseApproval} />);
    expect(screen.getByText('Test Workflow')).toBeInTheDocument();
  });

  it.each(['pending', 'approved', 'rejected', 'superseded'] as const)('says from whom and to whom it is when %s', (status) => {
    const sent = { status, operational_role_name: 'Finance', requested_by_email: 'jane@example.com' };
    const { container } = render(<ApprovalCard approval={{ ...baseApproval, ...sent }} />);
    expect(container).not.toHaveTextContent('jane@example.com');
    expect(screen.getByText('From: Jane Smith')).toBeInTheDocument();
    expect(screen.getByText('To: Finance')).toBeInTheDocument();
  });

  it('says when the sender and the role are not known', () => {
    render(<ApprovalCard approval={{ ...baseApproval, requested_by_name: null }} />);
    expect(screen.getByText('From: Unknown sender')).toBeInTheDocument();
    expect(screen.getByText('To: Anyone with the Builder role')).toBeInTheDocument();
  });

  it('says when the name of the sender is blank', () => {
    render(<ApprovalCard approval={{ ...baseApproval, requested_by_name: '   ' }} />);
    expect(screen.getByText('From: Unknown sender')).toBeInTheDocument();
    expect(screen.getByText('To: Anyone with the Builder role')).toBeInTheDocument();
  });

  it('renders the date', () => {
    render(<ApprovalCard approval={baseApproval} />);
    expect(screen.getByText('Mar 15')).toBeInTheDocument();
  });

  it('shows Pending badge for pending status', () => {
    render(<ApprovalCard approval={baseApproval} />);
    expect(screen.getByText('Pending')).toBeInTheDocument();
  });

  it('renders approved status correctly', () => {
    const approved: Approval = { ...baseApproval, status: 'approved' };
    render(<ApprovalCard approval={approved} />);
    expect(screen.getByText('Approved')).toBeInTheDocument();
  });

  it('renders rejected status correctly', () => {
    const rejected: Approval = { ...baseApproval, status: 'rejected' };
    render(<ApprovalCard approval={rejected} />);
    expect(screen.getByText('Rejected')).toBeInTheDocument();
  });

  it.each([
    ['nobody answered in time', approvalRow(TIMED_OUT), 'No answer in time.'],
    ['nobody gave advice in time', approvalRow({ ...TIMED_OUT, metadata: { ...FAILURE, resolved_via: 'expired' } as typeof FAILURE }), 'No answer in time.'],
    ['its run stopped', approvalRow({ status: 'superseded', metadata: { closed_by: 'plan_stopped' } }), 'The run was stopped.'],
  ])('is expired, and says why, when %s', (_why, approval, reason) => {
    render(<ApprovalCard approval={approval} />);
    expect(screen.getByText('Expired')).toBeInTheDocument();
    expect(screen.getByText(reason)).toBeInTheDocument();
    expect(screen.queryByText(/^(Rejected|Answered)$/)).not.toBeInTheDocument();
  });

  describe('with a deadline', () => {
    // Without a zone it is the time of this computer, so the text is the same everywhere.
    const expires_at = '2026-03-16T15:30:00';
    beforeEach(() => void vi.useFakeTimers({ now: new Date('2026-03-15T12:00:00') }));
    afterEach(() => void vi.useRealTimers());

    it.each([false, true])('says when it expires (compact: %s)', (compact) => {
      render(<ApprovalCard approval={{ ...baseApproval, expires_at }} compact={compact} />);
      expect(screen.getByText(/^Expires Mar 16, 3:30\sPM$/)).toBeInTheDocument();
    });

    it('does not say that it will expire when that time is over', () => {
      vi.setSystemTime(new Date('2026-03-16T15:31:00'));
      render(<ApprovalCard approval={{ ...baseApproval, expires_at }} />);
      expect(screen.getByText(/^Time to answer ended Mar 16, 3:30\sPM$/)).toBeInTheDocument();
    });

    it.each([
      ['it has none', { expires_at: null }], ['the server is older', {}], ['it was answered', { status: 'approved' as const, expires_at }],
    ])('says nothing of it when %s', (_when, over) => {
      const { container } = render(<ApprovalCard approval={{ ...baseApproval, ...over }} />);
      expect(container).not.toHaveTextContent(/expires|time to answer/i);
    });
  });

  it('shows Open button when showActions is true, status is pending, and onOpen is provided', () => {
    const onOpen = vi.fn();
    render(<ApprovalCard approval={baseApproval} showActions onOpen={onOpen} />);
    expect(screen.getByText('Open')).toBeInTheDocument();
  });

  it('calls onOpen when Open button is clicked', async () => {
    const user = userEvent.setup();
    const onOpen = vi.fn();
    render(<ApprovalCard approval={baseApproval} showActions onOpen={onOpen} />);
    await user.click(screen.getByText('Open'));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('does not show Open button when showActions is false', () => {
    render(<ApprovalCard approval={baseApproval} />);
    expect(screen.queryByText('Open')).not.toBeInTheDocument();
  });

  it('does not show Open button for resolved approvals', () => {
    const approved: Approval = { ...baseApproval, status: 'approved' };
    const onOpen = vi.fn();
    render(<ApprovalCard approval={approved} showActions onOpen={onOpen} />);
    expect(screen.queryByText('Open')).not.toBeInTheDocument();
  });

  it('does not show Open button when onOpen is not provided', () => {
    render(<ApprovalCard approval={baseApproval} showActions />);
    expect(screen.queryByText('Open')).not.toBeInTheDocument();
  });

  it('shows View button when onView is provided and showActions is false', () => {
    const onView = vi.fn();
    render(<ApprovalCard approval={baseApproval} onView={onView} />);
    expect(screen.getByText('View')).toBeInTheDocument();
    expect(screen.queryByText('Open')).not.toBeInTheDocument();
  });

  it('shows View button for approved approvals when onView is provided', () => {
    const onView = vi.fn();
    const approved: Approval = { ...baseApproval, status: 'approved' };
    render(<ApprovalCard approval={approved} onView={onView} />);
    expect(screen.getByText('View')).toBeInTheDocument();
  });

  it('shows View button for rejected approvals when onView is provided', () => {
    const onView = vi.fn();
    const rejected: Approval = { ...baseApproval, status: 'rejected' };
    render(<ApprovalCard approval={rejected} onView={onView} />);
    expect(screen.getByText('View')).toBeInTheDocument();
  });

  it('calls onView when View button is clicked', async () => {
    const user = userEvent.setup();
    const onView = vi.fn();
    render(<ApprovalCard approval={{ ...baseApproval, status: 'approved' }} onView={onView} />);
    await user.click(screen.getByText('View'));
    expect(onView).toHaveBeenCalledTimes(1);
  });

  it('shows Open instead of View when showActions is true and status is pending', () => {
    const onOpen = vi.fn();
    const onView = vi.fn();
    render(<ApprovalCard approval={baseApproval} showActions onOpen={onOpen} onView={onView} />);
    expect(screen.getByText('Open')).toBeInTheDocument();
    expect(screen.queryByText('View')).not.toBeInTheDocument();
  });

  it('does not show View button when onView is not provided', () => {
    render(<ApprovalCard approval={{ ...baseApproval, status: 'approved' }} />);
    expect(screen.queryByText('View')).not.toBeInTheDocument();
  });

  it('names what its button opens', () => {
    const { rerender } = render(<ApprovalCard approval={baseApproval} showActions onOpen={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Open Test Approval' })).toBeInTheDocument();
    rerender(<ApprovalCard approval={baseApproval} onView={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'View Test Approval' })).toBeInTheDocument();
  });
});
