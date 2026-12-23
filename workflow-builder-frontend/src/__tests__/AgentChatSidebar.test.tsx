import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';

const { mockThreads } = vi.hoisted(() => ({
  mockThreads: [
    { thread_id: 'thread-1', last_message: 'Hello agent', last_role: 'user', last_at: '2026-01-01' },
    { thread_id: 'thread-2', last_message: 'How does this work?', last_role: 'user', last_at: '2026-01-02' },
  ],
}));

vi.mock('../api/agents', () => ({
  listChatThreads: vi.fn().mockResolvedValue(mockThreads),
  deleteChatThread: vi.fn().mockResolvedValue(undefined),
}));

describe('AgentChatSidebar', () => {
  const onSelect = vi.fn();
  const onNewChat = vi.fn();

  beforeEach(() => {
    onSelect.mockClear();
    onNewChat.mockClear();
  });

  it('renders thread list', async () => {
    render(
      <AgentChatSidebar
        agentId="agent-1"
        activeThreadId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Hello agent')).toBeInTheDocument();
      expect(screen.getByText('How does this work?')).toBeInTheDocument();
    });
  });

  it('renders New Chat button', () => {
    render(
      <AgentChatSidebar
        agentId="agent-1"
        activeThreadId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    expect(screen.getByText('New Chat')).toBeInTheDocument();
  });

  it('calls onNewChat when New Chat clicked', () => {
    render(
      <AgentChatSidebar
        agentId="agent-1"
        activeThreadId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    fireEvent.click(screen.getByText('New Chat'));
    expect(onNewChat).toHaveBeenCalledOnce();
  });

  it('calls onSelect when a thread is clicked', async () => {
    render(
      <AgentChatSidebar
        agentId="agent-1"
        activeThreadId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Hello agent')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Hello agent'));
    expect(onSelect).toHaveBeenCalledWith('thread-1');
  });

  it('highlights active thread', async () => {
    render(
      <AgentChatSidebar
        agentId="agent-1"
        activeThreadId="thread-1"
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      const item = screen.getByText('Hello agent').closest('div');
      expect(item?.className).toContain('bg-surface-sunken');
    });
  });

  it('shows empty state when no threads', async () => {
    const { listChatThreads } = await import('../api/agents');
    (listChatThreads as any).mockResolvedValueOnce([]);

    render(
      <AgentChatSidebar
        agentId="agent-empty"
        activeThreadId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('No threads yet')).toBeInTheDocument();
    });
  });
});
