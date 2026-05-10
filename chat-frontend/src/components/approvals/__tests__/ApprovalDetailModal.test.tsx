import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import ApprovalDetailModal from '../ApprovalDetailModal';
import type { Approval } from '../../../types/approval';

const mockResolveApproval = vi.fn().mockResolvedValue({ id: 'test-1', status: 'approved' });
const mockSubscribeToApprovalRun = vi.fn();

vi.mock('../../../api/approvals', () => ({
  fetchApprovalsCategorised: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
  resolveApproval: vi.fn().mockResolvedValue({ id: 'test-1', status: 'approved' }),
}));

vi.mock('../../../stores/approvalStore', () => ({
  useApprovalStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ resolveApproval: mockResolveApproval }),
}));

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ subscribeToApprovalRun: mockSubscribeToApprovalRun }),
  setChatNavigate: vi.fn(),
  clearChatNavigate: vi.fn(),
}));

const baseApproval: Approval = {
  id: 'test-1',
  workflow_id: 'wf-1',
  workflow_name: 'Test Workflow',
  thread_id: 't-1',
  node_name: 'agent-1',
  title: 'Test Approval Title',
  description: 'Full description of the approval context that needs review',
  status: 'pending',
  operational_role_name: 'Editor',
  created_at: '2026-03-15T10:00:00Z',
};

describe('ApprovalDetailModal', () => {
  beforeEach(() => {
    mockResolveApproval.mockClear().mockResolvedValue({ id: 'test-1', status: 'approved' });
    mockSubscribeToApprovalRun.mockClear();
  });

  it('does not render when open is false', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={false} onClose={vi.fn()} /></MemoryRouter>);
    expect(screen.queryByText('Test Approval Title')).not.toBeInTheDocument();
  });

  it('does not render when approval is null', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={null} open={true} onClose={vi.fn()} /></MemoryRouter>);
    expect(screen.queryByText('Approve')).not.toBeInTheDocument();
  });

  it('renders full approval details when open', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);
    expect(screen.getByText('Test Approval Title')).toBeInTheDocument();
    expect(screen.getByText('Full description of the approval context that needs review')).toBeInTheDocument();
    expect(screen.getByText('Test Workflow')).toBeInTheDocument();
    expect(screen.getByText('Editor')).toBeInTheDocument();
    expect(screen.getByText('Mar 15, 2026')).toBeInTheDocument();
  });

  it('renders markdown images in description', () => {
    const imgUrl = 'https://example.com/assets/preview.png';
    const approval: Approval = {
      ...baseApproval,
      description: `Review this\n\n![Preview](${imgUrl})`,
    };
    render(<MemoryRouter><ApprovalDetailModal approval={approval} open={true} onClose={vi.fn()} /></MemoryRouter>);
    const img = screen.getByRole('img', { name: 'Preview' });
    expect(img).toHaveAttribute('src', imgUrl);
  });

  it('renders Approve, Reject, and Edit buttons', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);
    expect(screen.getByText('Approve')).toBeInTheDocument();
    expect(screen.getByText('Reject')).toBeInTheDocument();
    expect(screen.getByText('Edit')).toBeInTheDocument();
  });

  it('calls resolveApproval with approved on Approve click', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={onClose} /></MemoryRouter>);

    await user.click(screen.getByText('Approve'));

    await waitFor(() => {
      expect(mockResolveApproval).toHaveBeenCalledWith('test-1', 'approved', undefined);
    });
  });

  it('calls resolveApproval with rejected on Reject click', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={onClose} /></MemoryRouter>);

    await user.click(screen.getByText('Reject'));

    await waitFor(() => {
      expect(mockResolveApproval).toHaveBeenCalledWith('test-1', 'rejected', undefined);
    });
  });

  it('shows feedback textarea when Edit is clicked', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    await user.click(screen.getByText('Edit'));

    expect(screen.getByPlaceholderText('Explain what needs to be changed...')).toBeInTheDocument();
    expect(screen.getByText('Send Feedback')).toBeInTheDocument();
    expect(screen.queryByText('Edit')).not.toBeInTheDocument();
  });

  it('submits feedback as rejected with feedback text', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={onClose} /></MemoryRouter>);

    await user.click(screen.getByText('Edit'));
    await user.type(
      screen.getByPlaceholderText('Explain what needs to be changed...'),
      'Please fix the formatting',
    );
    await user.click(screen.getByText('Send Feedback'));

    await waitFor(() => {
      expect(mockResolveApproval).toHaveBeenCalledWith(
        'test-1',
        'rejected',
        'Please fix the formatting',
      );
    });
  });

  it('disables Send Feedback button when textarea is empty', async () => {
    const user = userEvent.setup();
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    await user.click(screen.getByText('Edit'));

    expect(screen.getByText('Send Feedback')).toBeDisabled();
  });

  it('shows inline error when feedback send fails', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    mockResolveApproval.mockRejectedValueOnce(new Error('Approval rejected by server'));
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={onClose} /></MemoryRouter>);

    await user.click(screen.getByText('Edit'));
    await user.type(screen.getByPlaceholderText('Explain what needs to be changed...'), 'Needs edits');
    await user.click(screen.getByText('Send Feedback'));

    await waitFor(() => {
      expect(screen.getByText('Approval rejected by server')).toBeInTheDocument();
    });
    expect(onClose).not.toHaveBeenCalled();
  });

  it('hides action buttons when readOnly is true', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} readOnly /></MemoryRouter>);
    expect(screen.getByText('Test Approval Title')).toBeInTheDocument();
    expect(screen.getByText('Full description of the approval context that needs review')).toBeInTheDocument();
    expect(screen.queryByText('Approve')).not.toBeInTheDocument();
    expect(screen.queryByText('Reject')).not.toBeInTheDocument();
    expect(screen.queryByText('Edit')).not.toBeInTheDocument();
  });

  it('still shows details in readOnly mode', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} readOnly /></MemoryRouter>);
    expect(screen.getByText('Test Workflow')).toBeInTheDocument();
    expect(screen.getByText('Editor')).toBeInTheDocument();
    expect(screen.getByText('Mar 15, 2026')).toBeInTheDocument();
  });

  it('subscribes to run events when resolve returns a run_id', async () => {
    const user = userEvent.setup();
    mockResolveApproval.mockResolvedValueOnce({
      id: 'test-1',
      status: 'approved',
      run_id: 'run-xyz-123',
    });
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    await user.click(screen.getByText('Approve'));

    await waitFor(() => {
      expect(mockSubscribeToApprovalRun).toHaveBeenCalledWith('run-xyz-123', 't-1', 'wf-1');
    });
  });

  it('does not subscribe when resolve returns no run_id', async () => {
    const user = userEvent.setup();
    mockResolveApproval.mockResolvedValueOnce({
      id: 'test-1',
      status: 'approved',
    });
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    await user.click(screen.getByText('Approve'));

    await waitFor(() => {
      expect(mockResolveApproval).toHaveBeenCalled();
    });
    expect(mockSubscribeToApprovalRun).not.toHaveBeenCalled();
  });

  it('renders original user input when present in metadata', () => {
    const approval: Approval = {
      ...baseApproval,
      metadata: {
        agent_name: 'Agent',
        action_type: 'guard',
        tool_name: 'some_tool',
        tool_display_name: 'Some Tool',
        content_preview: { type: 'review' },
        original_input: {
          query: 'Create a LinkedIn post about AI trends',
          attachments: [{ name: 'report.pdf', type: 'application/pdf' }],
        },
      },
    };
    render(<MemoryRouter><ApprovalDetailModal approval={approval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    expect(screen.getByText('User Request')).toBeInTheDocument();
    expect(screen.getByText('Create a LinkedIn post about AI trends')).toBeInTheDocument();
    expect(screen.getByText('report.pdf')).toBeInTheDocument();
  });

  it('does not render original input section when not present', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    expect(screen.queryByText('User Request')).not.toBeInTheDocument();
  });
});
