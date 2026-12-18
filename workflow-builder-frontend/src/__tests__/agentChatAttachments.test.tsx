import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import type { AgentChatEvent } from '../types/agent';
import type { Attachment } from '../types/execution';

vi.mock('../api/execution', () => ({
  uploadAttachment: vi.fn().mockResolvedValue({
    attachment: {
      file_url: 'https://storage.example.com/signed/report.pdf',
      file_type: 'pdf',
      mime_type: 'application/pdf',
      original_name: 'report.pdf',
    },
  }),
}));

const mockAttachment: Attachment = {
  file_url: 'https://storage.example.com/signed/report.pdf',
  file_type: 'pdf',
  mime_type: 'application/pdf',
  original_name: 'report.pdf',
};

let capturedOnEvent: ((event: AgentChatEvent) => void) | null = null;
let capturedOnDone: (() => void) | null = null;

const mockGetChatHistory = vi.fn();

vi.mock('../api/agents', () => ({
  streamAgentChat: vi.fn((_id, _msg, _thread, _att, onEvent, _onErr, onDone) => {
    capturedOnEvent = onEvent;
    capturedOnDone = onDone;
    return new AbortController();
  }),
  getChatHistory: (...args: unknown[]) => mockGetChatHistory(...args),
}));

describe('AgentChatPanel attachment display', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    capturedOnEvent = null;
    capturedOnDone = null;
    mockGetChatHistory.mockResolvedValue({ thread_id: 'thread-1', messages: [] });
  });

  it('shows attachment chips above user message after sending', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['dummy'], 'report.pdf', { type: 'application/pdf' });

    await act(async () => {
      await user.upload(fileInput, pdfFile);
    });

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Analyse this PDF');
    await user.click(screen.getByRole('button', { name: /send/i }));

    expect(screen.getByText('report.pdf')).toBeInTheDocument();
  });

  it('does not reload history when thread_id arrives during streaming', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Hello');
    await user.click(screen.getByRole('button', { name: /send/i }));

    mockGetChatHistory.mockClear();

    act(() => {
      capturedOnEvent?.({ type: 'thread_id', thread_id: 'new-thread-123' });
    });

    expect(mockGetChatHistory).not.toHaveBeenCalled();
  });

  it('names the file that is being read until something else happens', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);
    const ask = async () => {
      await user.type(screen.getByPlaceholderText('Type a message...'), 'Read it');
      await user.click(screen.getByRole('button', { name: /send/i }));
    };
    const say = (event: AgentChatEvent) => act(() => capturedOnEvent?.(event));
    await ask();
    say({ type: 'thread_id', thread_id: 'new-thread-123' });
    say({ type: 'doc_progress', filename: 'report.pdf' });
    // Each text of the line stays for a second.
    const aSecond = { timeout: 3000 };
    expect(await screen.findByText('Reading report.pdf...', {}, aSecond)).toBeInTheDocument();
    say({ type: 'doc_done', filename: 'report.pdf' });
    expect(await screen.findByText('Thinking…', {}, aSecond)).toBeInTheDocument();

    say({ type: 'doc_progress', filename: 'report.pdf' });
    say({ type: 'error', message: 'No.' });
    expect(screen.queryByText(/^Reading/)).not.toBeInTheDocument();
    await ask();
    expect(screen.queryByText(/^Reading/)).not.toBeInTheDocument();
  });

  it('preserves attachment on user message throughout streaming lifecycle', async () => {
    const user = userEvent.setup();
    render(<AgentChatPanel agentId="a1" />);

    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const pdfFile = new File(['dummy'], 'report.pdf', { type: 'application/pdf' });

    await act(async () => {
      await user.upload(fileInput, pdfFile);
    });

    const input = screen.getByPlaceholderText('Type a message...');
    await user.type(input, 'Read this');
    await user.click(screen.getByRole('button', { name: /send/i }));

    act(() => {
      capturedOnEvent?.({ type: 'thread_id', thread_id: 'thread-xyz' });
    });

    expect(screen.getByText('report.pdf')).toBeInTheDocument();

    act(() => {
      capturedOnEvent?.({ type: 'chunk', content: 'Processing your file...' });
    });

    expect(screen.getByText('report.pdf')).toBeInTheDocument();

    act(() => {
      capturedOnEvent?.({ type: 'done', response: 'Here is the analysis.' });
      capturedOnDone?.();
    });

    expect(screen.getByText('report.pdf')).toBeInTheDocument();
    expect(screen.getByText('Here is the analysis.')).toBeInTheDocument();
  });

  it('loads history with attachments when selecting a thread while idle', async () => {
    const historyMessages = [
      {
        id: 'msg-1',
        role: 'user' as const,
        content: 'Check this file',
        tool_calls: [],
        attachments: [mockAttachment],
        created_at: new Date().toISOString(),
      },
      {
        id: 'msg-2',
        role: 'assistant' as const,
        content: 'The PDF contains financial data.',
        tool_calls: [],
        attachments: [],
        created_at: new Date().toISOString(),
      },
    ];

    mockGetChatHistory.mockResolvedValue({
      thread_id: 'existing-thread',
      messages: historyMessages,
    });

    const { rerender } = render(
      <AgentChatPanel agentId="a1" selectedThreadId={null} />,
    );

    await act(async () => {
      rerender(
        <AgentChatPanel agentId="a1" selectedThreadId="existing-thread" />,
      );
    });

    await act(async () => {
      await vi.waitFor(() => {
        expect(mockGetChatHistory).toHaveBeenCalledWith('a1', 'existing-thread');
      });
    });

    expect(screen.getByText('report.pdf')).toBeInTheDocument();
    expect(screen.getByText('Check this file')).toBeInTheDocument();
    expect(screen.getByText('The PDF contains financial data.')).toBeInTheDocument();
  });
});
