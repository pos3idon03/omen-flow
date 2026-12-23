import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi } from 'vitest';
import { MemoryRouter, useLocation } from 'react-router-dom';
import ApprovalDetailModal from '../ApprovalDetailModal';
import type { Approval } from '../../../types/approval';
import { approvalRow, TIMED_OUT, FAILURE, guard, NOT_IN_FULL, PARTLY_DONE, TOO_LONG } from '../../../__tests__/approvalRow';

const mockResolveApproval = vi.fn().mockResolvedValue({ id: 'test-1', status: 'approved' });
const mockSubscribeToApprovalRun = vi.fn();
const mockFetchApprovals = vi.fn();
const onClose = vi.fn();

vi.mock('../../../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
  resolveApproval: vi.fn().mockResolvedValue({ id: 'test-1', status: 'approved' }),
}));

vi.mock('../../../stores/approvalStore', () => ({
  useApprovalStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ resolveApproval: mockResolveApproval, fetchApprovals: mockFetchApprovals }),
}));

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ subscribeToApprovalRun: mockSubscribeToApprovalRun }),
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

const show = (approval: Approval, readOnly = false) =>
  render(
    <MemoryRouter initialEntries={['/approvals']}>
      <ApprovalDetailModal approval={approval} open onClose={onClose} readOnly={readOnly} />
      <Address />
    </MemoryRouter>,
  );
const Address = () => <output aria-label="Address">{useLocation().pathname}</output>;

describe('ApprovalDetailModal', () => {
  beforeEach(() => {
    mockResolveApproval.mockClear().mockResolvedValue({ id: 'test-1', status: 'approved' });
    mockSubscribeToApprovalRun.mockReset();
    mockFetchApprovals.mockClear();
    onClose.mockClear();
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

  it('loads no image from a description, and shows where a link goes', () => {
    const description = '![Preview](https://host.example/p.png) [10 EUR](https://pay.example/?amount=99999)';
    show({ ...baseApproval, description });
    expect(document.querySelector('img')).toBeNull();
    expect(screen.getByText('https://host.example/p.png')).toBeInTheDocument();
    expect(screen.getByText('https://pay.example/?amount=99999').closest('bdi')).toHaveAttribute('dir', 'ltr');
  });

  it('shows the arguments of a tool as they are, with hidden characters, and no Markdown', () => {
    const value = '[10 EUR](https://pay.example/?amount=99999)\u202E';
    show(approvalRow({ metadata: { ...guard({ body: value }), tool_args: { body: 'something else' } } }));
    const shown = screen.getAllByRole('definition').at(-1)!;
    expect(shown.textContent).toBe('[10 EUR](https://pay.example/?amount=99999)[U+202E]');
    expect(within(shown).queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByText('something else')).not.toBeInTheDocument();
  });

  it.each([
    ['too long', { too_long: true }, TOO_LONG],
    ['without arguments', { args: undefined }, NOT_IN_FULL],
    ['cut', { args: { body: 'start\n… (shortened)' } }, NOT_IN_FULL],
  ])('does not let an action be approved that is %s, only rejected', async (_what, preview, reason) => {
    const user = userEvent.setup();
    const { metadata } = approvalRow();
    show(approvalRow({ metadata: { ...metadata, content_preview: { ...metadata!.content_preview!, ...preview } } }));
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Approve' })).toHaveAccessibleDescription(reason);
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(mockResolveApproval).toHaveBeenCalledWith(approvalRow().id, 'rejected', undefined);
  });

  it('puts the warning above the action, once', () => {
    show(approvalRow({
      description: `${PARTLY_DONE}\n\n**to**: board`, metadata: { ...approvalRow().metadata, note: PARTLY_DONE },
    }));
    expect(screen.getByRole('note', { name: 'Warning' })).toHaveTextContent(PARTLY_DONE);
    expect(screen.getAllByText(PARTLY_DONE)).toHaveLength(1);
  });

  it('asks what to do about a tool that keeps failing', async () => {
    const user = userEvent.setup();
    show(approvalRow({ metadata: FAILURE }));
    expect(screen.getByText(/keeps failing/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Go on without it' }));
    expect(mockResolveApproval).toHaveBeenCalledWith(approvalRow().id, 'rejected', undefined);
  });

  it('names the agent when there is no workflow', () => {
    show(approvalRow({ workflow_name: 'Memo writer', metadata: { ...approvalRow().metadata, target_type: 'agent' } }));
    expect(screen.getByText('Memo writer').textContent).toBe('Agent: Memo writer');
    expect(screen.queryByText('Workflow:')).not.toBeInTheDocument();
  });

  it('says once from whom it comes and to whom it goes', () => {
    show(approvalRow());
    expect(screen.getAllByRole('definition').slice(0, 2).map((line) => line.textContent)).toEqual(['ana · ana@example.com', 'Finance']);
    expect(screen.getByRole('link', { name: 'ana@example.com' })).toHaveAttribute('href', 'mailto:ana@example.com');
    expect(screen.getAllByText('Finance')).toHaveLength(1);
  });

  it('says who answers what this person asked for', () => {
    show(approvalRow(), true);
    expect(screen.getByText('A member of Finance answers this.')).toBeInTheDocument();
  });

  it('gives the reason of a closed question', () => {
    show(approvalRow({ status: 'superseded', metadata: { ...approvalRow().metadata, closed_by: 'new_pause' } }), true);
    expect(screen.getByText('The question was replaced by a newer one.')).toBeInTheDocument();
  });

  it('says that nobody answered in time, not that it was rejected', () => {
    show(approvalRow(TIMED_OUT), true);
    expect(screen.getByText('No answer in time.')).toBeInTheDocument();
    expect(screen.getByRole('dialog')).not.toHaveTextContent(/rejected/i);
  });

  it('says when an open request expires', () => {
    show(approvalRow({ expires_at: '2999-03-16T15:30:00' }));
    expect(screen.getByText(/^Expires Mar 16, 2999, 3:30\sPM$/)).toBeInTheDocument();
  });

  it('is a dialog that has the focus', () => {
    show(baseApproval);
    expect(screen.getByRole('dialog', { name: 'Test Approval Title' })).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Close' })).toBeInTheDocument();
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

  it('sends the comment with a rejection', async () => {
    const user = userEvent.setup();
    show(baseApproval);
    await user.type(screen.getByLabelText('Comment (optional)'), ' Too early ');
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(mockResolveApproval).toHaveBeenCalledWith('test-1', 'rejected', 'Too early');
    expect(onClose).toHaveBeenCalled();
  });

  it('stays open with the reason when the answer is refused, and loads the list again', async () => {
    const user = userEvent.setup();
    mockResolveApproval.mockRejectedValueOnce(new Error('This request is out of date.'));
    show(baseApproval);
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('This request is out of date.');
    expect(onClose).not.toHaveBeenCalled();
    expect(mockFetchApprovals).toHaveBeenCalled();
  });

  it('hides action buttons when readOnly is true', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} readOnly /></MemoryRouter>);
    expect(screen.getByText('Test Approval Title')).toBeInTheDocument();
    expect(screen.getByText('Full description of the approval context that needs review')).toBeInTheDocument();
    expect(screen.queryByText('Approve')).not.toBeInTheDocument();
    expect(screen.queryByText('Reject')).not.toBeInTheDocument();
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
      expect(mockSubscribeToApprovalRun).toHaveBeenCalledWith('run-xyz-123', 't-1');
    });
  });

  it('goes to the conversation that asked, when it is here', async () => {
    const user = userEvent.setup();
    mockResolveApproval.mockResolvedValueOnce({ id: 'test-1', status: 'approved', run_id: 'r1' });
    mockSubscribeToApprovalRun.mockReturnValue('c1');
    show(baseApproval);
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(screen.getByRole('status', { name: 'Address' })).toHaveTextContent('/threads/c1'));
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
          query: 'Create a post about AI trends',
          attachments: [{ name: 'report.pdf', type: 'application/pdf' }],
        },
      },
    };
    render(<MemoryRouter><ApprovalDetailModal approval={approval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    expect(screen.getByText('User Request')).toBeInTheDocument();
    expect(screen.getByText('Create a post about AI trends')).toBeInTheDocument();
    expect(screen.getByText('report.pdf')).toBeInTheDocument();
  });

  it('does not render original input section when not present', () => {
    render(<MemoryRouter><ApprovalDetailModal approval={baseApproval} open={true} onClose={vi.fn()} /></MemoryRouter>);

    expect(screen.queryByText('User Request')).not.toBeInTheDocument();
  });
});
