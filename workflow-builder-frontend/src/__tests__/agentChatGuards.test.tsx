import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentChatPanel from '../components/agents/AgentChatPanel';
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
  resumeAgentChat: vi.fn((_agentId, _threadId, _decision, _feedback, onEvent, _onErr, onDone) => {
    mockResume(_agentId, _threadId, _decision, _feedback);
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

  async function sendMessageAndTriggerGuard() {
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
      capturedOnEvent!({
        type: 'guard_pending',
        interrupted: true,
        interrupt_type: 'guard',
        tool_name: 'send_email',
        tool_display_name: 'Send Email',
        tool_args: { to: 'user@example.com', subject: 'Hello' },
        agent_name: 'email_agent',
      });
    });

    await act(async () => {
      capturedOnDone!();
    });
  }

  it('shows guard approval card when guard_pending event is received', async () => {
    await sendMessageAndTriggerGuard();

    expect(screen.getByText('Tool Approval Required')).toBeInTheDocument();
    expect(screen.getByText('Send Email')).toBeInTheDocument();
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

    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'approved', undefined);
  });

  it('calls resumeAgentChat with rejected on reject click', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    const rejectBtn = screen.getByRole('button', { name: /reject/i });
    await user.click(rejectBtn);

    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'rejected', undefined);
  });

  it('includes feedback when rejecting with feedback', async () => {
    const user = userEvent.setup();
    await sendMessageAndTriggerGuard();

    const feedbackInput = screen.getByPlaceholderText(/feedback/i);
    await user.type(feedbackInput, 'Not appropriate');

    const rejectBtn = screen.getByRole('button', { name: /reject/i });
    await user.click(rejectBtn);

    expect(mockResume).toHaveBeenCalledWith('a1', 'thread-abc', 'rejected', 'Not appropriate');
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
});
