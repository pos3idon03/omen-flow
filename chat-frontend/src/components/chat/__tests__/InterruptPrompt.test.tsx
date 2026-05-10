import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import InterruptPrompt from '../InterruptPrompt';

const mockResumeInterrupt = vi.fn();

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ resumeInterrupt: mockResumeInterrupt }),
}));

describe('InterruptPrompt', () => {
  afterEach(() => vi.clearAllMocks());

  describe('approval mode (interruptType=input)', () => {
    it('renders Approve, Reject, and Edit buttons', () => {
      render(
        <InterruptPrompt
          prompt="Review the proposal"
          interruptType="input"
        />,
      );

      expect(screen.getByText('Approve')).toBeInTheDocument();
      expect(screen.getByText('Reject')).toBeInTheDocument();
      expect(screen.getByText('Edit')).toBeInTheDocument();
    });

    it('sends "approved" when Approve is clicked', () => {
      render(
        <InterruptPrompt
          prompt="Review the proposal"
          interruptType="input"
        />,
      );

      fireEvent.click(screen.getByText('Approve'));
      expect(mockResumeInterrupt).toHaveBeenCalledWith('approved');
    });

    it('sends "rejected" when Reject is clicked', () => {
      render(
        <InterruptPrompt
          prompt="Review the proposal"
          interruptType="input"
        />,
      );

      fireEvent.click(screen.getByText('Reject'));
      expect(mockResumeInterrupt).toHaveBeenCalledWith('rejected');
    });

    it('shows textarea when Edit is clicked and submits feedback', () => {
      render(
        <InterruptPrompt
          prompt="Review the proposal"
          interruptType="input"
        />,
      );

      fireEvent.click(screen.getByText('Edit'));
      const textarea = screen.getByPlaceholderText(/Describe what changes/i);
      expect(textarea).toBeInTheDocument();

      fireEvent.change(textarea, { target: { value: 'add resistant bands' } });
      fireEvent.click(screen.getByText('Submit Changes'));
      expect(mockResumeInterrupt).toHaveBeenCalledWith('edit: add resistant bands');
    });

    it('Cancel in edit mode returns to buttons', () => {
      render(
        <InterruptPrompt
          prompt="Review the proposal"
          interruptType="input"
        />,
      );

      fireEvent.click(screen.getByText('Edit'));
      expect(screen.getByText('Submit Changes')).toBeInTheDocument();

      fireEvent.click(screen.getByText('Cancel'));
      expect(screen.getByText('Approve')).toBeInTheDocument();
      expect(screen.getByText('Edit')).toBeInTheDocument();
    });
  });

  describe('clarification mode (interruptType=clarification)', () => {
    it('renders text input and send button', () => {
      render(
        <InterruptPrompt
          prompt="What is your budget?"
          interruptType="clarification"
        />,
      );

      expect(screen.getByPlaceholderText('Type your response...')).toBeInTheDocument();
      expect(screen.getByText('Send')).toBeInTheDocument();
      expect(screen.queryByText('Approve')).not.toBeInTheDocument();
    });

    it('sends custom text when Send is clicked', () => {
      render(
        <InterruptPrompt
          prompt="What is your budget?"
          interruptType="clarification"
        />,
      );

      const input = screen.getByPlaceholderText('Type your response...');
      fireEvent.change(input, { target: { value: '50000 EUR' } });
      fireEvent.click(screen.getByText('Send'));
      expect(mockResumeInterrupt).toHaveBeenCalledWith('50000 EUR');
    });
  });

  describe('no duplicate prompt text', () => {
    it('does not render the prompt text in the approval prompt area', () => {
      const { container } = render(
        <InterruptPrompt
          prompt="Review the proposal"
          interruptType="input"
        />,
      );

      const textContent = container.textContent ?? '';
      const occurrences = textContent.split('Review the proposal').length - 1;
      expect(occurrences).toBeLessThanOrEqual(1);
    });
  });

  describe('external channel', () => {
    it('renders waiting message for external channel', () => {
      render(
        <MemoryRouter>
          <InterruptPrompt
            prompt="Review the proposal"
            interruptType="input"
            notificationChannel="slack"
          />
        </MemoryRouter>,
      );

      expect(screen.getByText(/Waiting for a response in Slack/)).toBeInTheDocument();
      expect(screen.queryByText('Approve')).not.toBeInTheDocument();
    });

    it('shows approvals-page link when channel is approvals page', () => {
      render(
        <MemoryRouter>
          <InterruptPrompt
            prompt="Review the proposal"
            interruptType="input"
            notificationChannel="approvals_page"
          />
        </MemoryRouter>,
      );

      expect(screen.getByRole('link', { name: 'Open approvals page' })).toHaveAttribute('href', '/approvals');
    });
  });
});
