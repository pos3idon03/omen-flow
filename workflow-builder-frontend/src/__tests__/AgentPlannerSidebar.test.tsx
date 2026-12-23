import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import AgentPlannerSidebar from '../components/agents/AgentPlannerSidebar';

const { mockConversations } = vi.hoisted(() => ({
  mockConversations: [
    { id: 'conv-1', title: 'Research Agent', user_id: 'u1', created_at: '2026-01-01', messages: [] },
    { id: 'conv-2', title: 'Support Agent', user_id: 'u1', created_at: '2026-01-02', messages: [] },
  ],
}));

vi.mock('../api/agents', () => ({
  listPlannerConversations: vi.fn().mockResolvedValue({
    conversations: mockConversations,
    total: 2,
  }),
  deletePlannerConversation: vi.fn().mockResolvedValue(undefined),
}));

describe('AgentPlannerSidebar', () => {
  const onSelect = vi.fn();
  const onNewChat = vi.fn();

  beforeEach(() => {
    onSelect.mockClear();
    onNewChat.mockClear();
  });

  it('renders conversation list', async () => {
    render(
      <AgentPlannerSidebar
        activeConversationId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Research Agent')).toBeInTheDocument();
      expect(screen.getByText('Support Agent')).toBeInTheDocument();
    });
  });

  it('renders New Chat button', () => {
    render(
      <AgentPlannerSidebar
        activeConversationId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    expect(screen.getByText('New Chat')).toBeInTheDocument();
  });

  it('calls onNewChat when New Chat clicked', () => {
    render(
      <AgentPlannerSidebar
        activeConversationId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    fireEvent.click(screen.getByText('New Chat'));
    expect(onNewChat).toHaveBeenCalledOnce();
  });

  it('calls onSelect when a conversation is clicked', async () => {
    render(
      <AgentPlannerSidebar
        activeConversationId={null}
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Research Agent')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Research Agent'));
    expect(onSelect).toHaveBeenCalledWith('conv-1');
  });

  it('highlights active conversation', async () => {
    render(
      <AgentPlannerSidebar
        activeConversationId="conv-1"
        onSelect={onSelect}
        onNewChat={onNewChat}
      />,
    );

    await waitFor(() => {
      const item = screen.getByText('Research Agent').closest('div');
      expect(item?.className).toContain('bg-surface-sunken');
    });
  });
});
