import { render, screen, fireEvent } from '@testing-library/react';
import WorkflowConfirmation from '../WorkflowConfirmation';
import type { PendingRouteMatch } from '../../../types/chat';

const mockConfirmWorkflow = vi.fn();
const mockRejectWorkflow = vi.fn();
const mockSubmitClarification = vi.fn();
const mockSelectAlternative = vi.fn();
const mockCancelRouteMatch = vi.fn();

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({
      confirmWorkflow: mockConfirmWorkflow,
      rejectWorkflow: mockRejectWorkflow,
      submitRoutingClarification: mockSubmitClarification,
      selectAlternative: mockSelectAlternative,
      cancelRouteMatch: mockCancelRouteMatch,
      running: false,
    }),
}));

const basePending: PendingRouteMatch = {
  userMessage: 'Generate a report',
  matchedWorkflow: {
    id: 'wf-1',
    name: 'Report Generator',
    description: 'Generates weekly reports from data',
  },
  alternatives: [
    { id: 'wf-2', name: 'Data Analyzer', description: 'Analyzes CSV data sets' },
    { id: 'wf-3', name: 'Email Drafter', description: 'Drafts professional emails' },
  ],
  rejected: false,
};

describe('WorkflowConfirmation', () => {
  afterEach(() => vi.clearAllMocks());

  describe('initial confirmation state', () => {
    it('renders matched workflow name and description', () => {
      render(<WorkflowConfirmation pending={basePending} />);

      expect(screen.getByText('Report Generator')).toBeInTheDocument();
      expect(screen.getByText('Generates weekly reports from data')).toBeInTheDocument();
    });

    it('renders Yes and Reject buttons', () => {
      render(<WorkflowConfirmation pending={basePending} />);

      expect(screen.getByText('Yes')).toBeInTheDocument();
      expect(screen.getByText('Reject')).toBeInTheDocument();
    });

    it('calls confirmWorkflow when Yes is clicked', () => {
      render(<WorkflowConfirmation pending={basePending} />);

      fireEvent.click(screen.getByText('Yes'));
      expect(mockConfirmWorkflow).toHaveBeenCalledOnce();
    });

    it('calls rejectWorkflow when Reject is clicked', () => {
      render(<WorkflowConfirmation pending={basePending} />);

      fireEvent.click(screen.getByText('Reject'));
      expect(mockRejectWorkflow).toHaveBeenCalledWith('');
    });

    it('opens clarify form and calls submitRoutingClarification', async () => {
      mockSubmitClarification.mockResolvedValue(undefined);
      render(<WorkflowConfirmation pending={basePending} />);

      fireEvent.click(screen.getByText('Clarify'));
      fireEvent.change(
        screen.getByPlaceholderText('e.g. I need to process invoices, not customer support...'),
        { target: { value: 'Need invoicing' } },
      );
      fireEvent.click(screen.getByText('Re-suggest workflows'));

      expect(mockSubmitClarification).toHaveBeenCalledWith('Need invoicing');
    });
  });

  describe('rejection reason state', () => {
    const rejectedPending: PendingRouteMatch = {
      ...basePending,
      rejected: true,
    };

    it('renders reason input after rejection', () => {
      render(<WorkflowConfirmation pending={rejectedPending} />);

      expect(screen.getByPlaceholderText('Describe why...')).toBeInTheDocument();
      expect(screen.getByText('Submit')).toBeInTheDocument();
    });

    it('calls rejectWorkflow with reason on submit', () => {
      render(<WorkflowConfirmation pending={rejectedPending} />);

      const input = screen.getByPlaceholderText('Describe why...');
      fireEvent.change(input, { target: { value: 'I need something different' } });
      fireEvent.click(screen.getByText('Submit'));

      expect(mockRejectWorkflow).toHaveBeenCalledWith('I need something different');
    });

    it('submit is disabled when reason is empty', () => {
      render(<WorkflowConfirmation pending={rejectedPending} />);

      const submitBtn = screen.getByText('Submit').closest('button')!;
      expect(submitBtn).toBeDisabled();
    });

    it('renders cancel link', () => {
      render(<WorkflowConfirmation pending={rejectedPending} />);

      fireEvent.click(screen.getByText('Cancel'));
      expect(mockCancelRouteMatch).toHaveBeenCalledOnce();
    });
  });

  describe('alternatives list', () => {
    it('renders alternatives when reason has been submitted', () => {
      const pending: PendingRouteMatch = {
        ...basePending,
        rejected: true,
        rejectionReason: 'Wrong workflow',
      };

      render(<WorkflowConfirmation pending={pending} />);

      const input = screen.getByPlaceholderText('Describe why...');
      fireEvent.change(input, { target: { value: 'Reason' } });
      fireEvent.click(screen.getByText('Submit'));

      expect(screen.getByText('Data Analyzer')).toBeInTheDocument();
      expect(screen.getByText('Email Drafter')).toBeInTheDocument();
    });

    it('calls selectAlternative when an alternative is selected', () => {
      const pending: PendingRouteMatch = {
        ...basePending,
        rejected: true,
        rejectionReason: 'Wrong workflow',
      };

      render(<WorkflowConfirmation pending={pending} />);

      const input = screen.getByPlaceholderText('Describe why...');
      fireEvent.change(input, { target: { value: 'Reason' } });
      fireEvent.click(screen.getByText('Submit'));

      const selectButtons = screen.getAllByText('Select');
      fireEvent.click(selectButtons[0]);
      expect(mockSelectAlternative).toHaveBeenCalledWith('wf-2');
    });
  });

  describe('no match state', () => {
    it('shows no-match message when matchedWorkflow is null and not rejected', () => {
      const pending: PendingRouteMatch = {
        userMessage: 'something weird',
        matchedWorkflow: null,
        alternatives: [],
        rejected: false,
      };

      render(<WorkflowConfirmation pending={pending} />);

      expect(screen.getByText('No matching workflow found')).toBeInTheDocument();
      expect(screen.getByText('Dismiss')).toBeInTheDocument();
    });

    it('calls cancelRouteMatch when Dismiss is clicked', () => {
      const pending: PendingRouteMatch = {
        userMessage: 'something weird',
        matchedWorkflow: null,
        alternatives: [],
        rejected: false,
      };

      render(<WorkflowConfirmation pending={pending} />);

      fireEvent.click(screen.getByText('Dismiss'));
      expect(mockCancelRouteMatch).toHaveBeenCalledOnce();
    });
  });

  describe('rejected with no alternatives', () => {
    it('shows no-match message after rejection reason when no alternatives exist', () => {
      const pending: PendingRouteMatch = {
        ...basePending,
        alternatives: [],
        rejected: true,
      };

      render(<WorkflowConfirmation pending={pending} />);

      const input = screen.getByPlaceholderText('Describe why...');
      fireEvent.change(input, { target: { value: 'Wrong' } });
      fireEvent.click(screen.getByText('Submit'));

      expect(screen.getByText('No alternative workflows found')).toBeInTheDocument();
    });
  });
});
