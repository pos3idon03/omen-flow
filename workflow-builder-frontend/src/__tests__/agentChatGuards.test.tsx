import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import { guardEvent, NOT_IN_FULL, PARTLY_DONE, TOO_LONG } from './approvalRow';
import type { AgentChatEvent } from '../types/agent';

let capturedOnEvent: ((event: AgentChatEvent) => void) | null = null;
let capturedOnDone: (() => void) | null = null;

const mockGetChatHistory = vi.fn();
const mockResume = vi.fn();

vi.mock('../api/execution', () => ({
  uploadAttachment: vi.fn(),
}));

vi.mock('../api/agents', () => ({
  streamAgentChat: vi.fn((_id, _msg, _thread, _att, onEvent, _onErr, onDone) => {
    capturedOnEvent = onEvent;
    capturedOnDone = onDone;
    return new AbortController();
  }),
  resumeAgentChat: vi.fn((_agentId, _threadId, _decision, _feedback, onEvent, _onErr, onDone, interruptId) => {
    mockResume(_agentId, _threadId, _decision, _feedback, interruptId);
    capturedOnEvent = onEvent;
    capturedOnDone = onDone;
    return new AbortController();
  }),
  getChatHistory: (...args: unknown[]) => mockGetChatHistory(...args),
}));

describe('AgentChatPanel guard approval', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedOnEvent = null;
    capturedOnDone = null;
    mockGetChatHistory.mockResolvedValue({ thread_id: 'thread-1', messages: [] });
  });

  async function sendMessageAndTriggerGuard(
    asked: Partial<AgentChatEvent> = guardEvent({ to: 'user@example.com', subject: 'Hello' }),
  ) {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Do something');

    const sendBtn = screen.getByRole('button', { name: /send/i });
    await user.click(sendBtn);

    expect(capturedOnEvent).not.toBeNull();

    await act(async () => {
      capturedOnEvent!({ type: 'thread_id', thread_id: 'thread-abc' });
      capturedOnEvent!({ type: 'thinking', content: 'Let me execute send_email...' });
      capturedOnEvent!({ ...asked, type: 'guard_pending' });
      capturedOnEvent!({ ...asked, type: 'interrupt' });
    });

    await act(async () => {
      capturedOnDone!();
    });
  }

  it('shows guard approval card when guard_pending event is received', async () => {
    await sendMessageAndTriggerGuard();

    expect(screen.getByText('Tool Approval Required')).toBeInTheDocument();
    expect(screen.getByText('Send Memo')).toBeInTheDocument();
    expect(screen.getByText('user@example.com')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /approve/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /reject/i })).toBeInTheDocument();
  });

  it('disables message input when guard is pending', async () => {
    await sendMessageAndTriggerGuard();

    const input = screen.getByPlaceholderText('Type a message...');
    expect(input).toBeDisabled();
  });

  it('calls resumeAgentChat with approved on approve click', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    const approveBtn = screen.getByRole('button', { name: /approve/i });
    await user.click(approveBtn);

    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'approved', undefined, 'i1');
  });

  it('calls resumeAgentChat with rejected on reject click', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    const rejectBtn = screen.getByRole('button', { name: /reject/i });
    await user.click(rejectBtn);

    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'rejected', undefined, 'i1');
  });

  it('includes feedback when rejecting with feedback', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    const feedbackInput = screen.getByLabelText(/comment/i);
    await user.type(feedbackInput, 'Not appropriate');

    const rejectBtn = screen.getByRole('button', { name: /reject/i });
    await user.click(rejectBtn);

    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'rejected', 'Not appropriate', 'i1');
  });

  it('clears guard state on new chat', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    expect(screen.getByText('Tool Approval Required')).toBeInTheDocument();

    const newChatBtn = screen.getByTitle('Start new chat');
    await user.click(newChatBtn);

    expect(screen.queryByText('Tool Approval Required')).not.toBeInTheDocument();
  });

  it('shows done message after successful resume', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    const approveBtn = screen.getByRole('button', { name: /approve/i });
    await user.click(approveBtn);

    await act(async () => {
      capturedOnEvent!({ type: 'chunk', content: 'Email sent successfully!' });
      capturedOnEvent!({ type: 'done', response: 'Email sent successfully!' });
    });

    await act(async () => {
      capturedOnDone!();
    });

    await waitFor(() => {
      expect(screen.getByText('Email sent successfully!')).toBeInTheDocument();
    });
  });

  it('displays tool args in the approval card', async () => {
    await sendMessageAndTriggerGuard();

    expect(screen.getByText('to:')).toBeInTheDocument();
    expect(screen.getByText('subject:')).toBeInTheDocument();
    expect(screen.getByText('Hello')).toBeInTheDocument();
  });

  it('shows all of a long argument that the event also carries shortened', async () => {
    const body = `${'x'.repeat(3000)} the end`;
    await sendMessageAndTriggerGuard(guardEvent({ body }));
    expect(screen.getByText(body)).toBeInTheDocument();
    expect(screen.queryByText(/hortened/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
  });

  const cut = { to: 'board', body: 'start\n… (shortened)' };
  it.each([
    ['it is too long', guardEvent(cut, { too_long: true }), TOO_LONG],
    ['it is cut without saying so', guardEvent(cut), NOT_IN_FULL],
    ['the arguments are missing', { ...guardEvent({ to: 'board' }), approval_metadata: undefined }, NOT_IN_FULL],
  ])('can only be rejected when %s', async (_why, asked, reason) => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard(asked);
    const approve = screen.getByRole('button', { name: 'Approve' });
    expect(approve).toBeDisabled();
    expect(approve).toHaveAccessibleDescription(reason);
    expect(screen.getByText('board')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'rejected', undefined, 'i1');
  });

  it('starts at the top of the request, not at its buttons', async () => {
    const scrolled = vi.fn();
    // New versions of Chrome return a promise here, which must not become the clean-up of an effect.
    Element.prototype.scrollIntoView = function scroll(options) {
      scrolled(this, options);
      return Promise.resolve() as never;
    };
    await sendMessageAndTriggerGuard();
    const card = screen.getByRole('group', { name: 'Tool Approval Required' });
    expect(scrolled).toHaveBeenLastCalledWith(card, { block: 'start' });
    await userEvent.setup().click(screen.getByRole('button', { name: 'Approve' }));
    expect(mockResume).toHaveBeenCalled();
    expect(card).not.toBeInTheDocument();
    Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
  });

  it('shows a warning that comes with the question', async () => {
    const asked = guardEvent({ to: 'board' });
    await sendMessageAndTriggerGuard({ ...asked, approval_metadata: { ...asked.approval_metadata, note: PARTLY_DONE } });
    expect(screen.getByRole('note', { name: 'Warning' })).toHaveTextContent(PARTLY_DONE);
  });
});
