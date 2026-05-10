import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import InterruptPrompt from '../components/chat/InterruptPrompt';

vi.mock('../stores/chatStore', () => ({
  useChatStore: () => vi.fn(),
}));

describe('InterruptPrompt', () => {
  describe('approvals_page channel', () => {
    it('renders wait text instead of approve/reject buttons', () => {
      render(
        <InterruptPrompt
          prompt="Review the post"
          notificationChannel="approvals_page"
          interruptType="input"
          nodeName="Final Post Approver"
        />,
      );

      expect(screen.getByText(/sent for approval/i)).toBeInTheDocument();
      expect(screen.getByText(/Approvals Page/i)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /reject/i })).not.toBeInTheDocument();
    });

    it('displays the node name when provided', () => {
      render(
        <InterruptPrompt
          prompt="Review"
          notificationChannel="approvals_page"
          nodeName="Final Post Approver"
        />,
      );

      expect(screen.getByText('Final Post Approver')).toBeInTheDocument();
    });
  });

  describe('slack channel', () => {
    it('renders wait text for Slack channel', () => {
      render(
        <InterruptPrompt
          prompt="Approve this"
          notificationChannel="slack"
          interruptType="input"
        />,
      );

      expect(screen.getByText(/Approval requested via Slack/i)).toBeInTheDocument();
      expect(screen.getByText(/Waiting for a response in Slack/i)).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /approve/i })).not.toBeInTheDocument();
    });
  });

  describe('no external channel (in-chat approval)', () => {
    it('renders approve/reject buttons for input interrupt type', () => {
      render(
        <InterruptPrompt
          prompt="Review the content"
          interruptType="input"
        />,
      );

      expect(screen.getByRole('button', { name: /approve/i })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /reject/i })).toBeInTheDocument();
    });
  });
});
