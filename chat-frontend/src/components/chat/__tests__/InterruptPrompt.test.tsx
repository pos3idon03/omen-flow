import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import InterruptPrompt from '../InterruptPrompt';
import { guardEvent } from '../../../__tests__/approvalRow';
import { toMessages } from '../../../stores/storedRows';
import { questionOf } from '../../../utils/runQuestions';
import type { ChatMessage } from '../../../types/chat';

const decideInterrupt = vi.fn();
const reloadInterrupt = vi.fn();

vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (selector: (s: Record<string, unknown>) => unknown) => selector({ decideInterrupt, reloadInterrupt }),
}));

const message = (fields: Record<string, unknown>): ChatMessage => toMessages([{
  id: 'm1', chat_id: 'c1', query: 'Go', response: 'Review the proposal', order_number: 1, workflow_name: null, message_type: 'clarifier',
  created_at: '2026-12-01T10:00:00Z', metadata: { interrupt_id: 'i1', interrupt_type: 'input', ...fields },
}])[1];
const show = (shown: ChatMessage) => {
  render(<MemoryRouter><InterruptPrompt message={shown} /></MemoryRouter>);
  return userEvent.setup();
};

describe('InterruptPrompt', () => {
  afterEach(() => vi.clearAllMocks());

  it.each(['input', 'gate'])('decides about the work of a step with buttons: %s', async (interrupt_type) => {
    const user = show(message({ interrupt_type }));
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(decideInterrupt.mock.lastCall![0]).toBe('approved');
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(decideInterrupt.mock.lastCall![0]).toBe('rejected');
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument();
    expect(screen.getByText(/or type what should change/)).toBeInTheDocument();
  });

  it('leaves a question for a text to the message box', () => {
    show(message({ interrupt_type: 'clarification' }));
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  it('offers no Approve without the id of the question', async () => {
    const user = show(message({ interrupt_id: undefined }));
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Show it again' }));
    expect(reloadInterrupt).toHaveBeenCalledTimes(1);
    expect(decideInterrupt).not.toHaveBeenCalled();
  });

  it('offers no Approve for a tool without its arguments', async () => {
    show(message({ interrupt_type: 'guard' }));
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show it again' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reject' })).toBeInTheDocument();
  });

  it('decides about a tool with its arguments', async () => {
    const user = show({ ...message({}), interruptType: 'guard', question: questionOf(guardEvent({ to: 'board' })) });
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(decideInterrupt.mock.lastCall![0]).toBe('approved');
  });

  it.each(['slack', 'approvals_page'])('links to the approvals when a reviewer answers: %s', (notification_channel) => {
    show(message({ notification_channel }));
    expect(screen.getByRole('link', { name: /open approvals/i })).toHaveAttribute('href', '/approvals');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });
});
