import { describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';

vi.mock('../api/agents', () => ({
  streamAgentPlanner: (
    _request: unknown,
    onEvent: (event: any) => void,
    _onError: (err: Error) => void,
    onDone: () => void,
  ) => {
    onEvent({ type: 'phase_start', phase: 'prompt_generator' });
    onEvent({
      type: 'result',
      content: '## Summary\nA support agent\n## Role\nYou are a support assistant.',
    });
    onDone();
    return new AbortController();
  },
  getPlannerConversation: vi.fn().mockResolvedValue({
    id: 'conv-1',
    title: 'Test',
    messages: [],
  }),
  savePlannerMessage: vi.fn().mockResolvedValue({
    id: 'msg-1',
    conversation_id: 'conv-1',
    role: 'user',
    content: 'test',
  }),
  createPlannerConversation: vi.fn().mockResolvedValue({
    id: 'conv-new',
    title: 'New Planner Chat',
    messages: [],
  }),
}));

describe('AgentPlannerChatPanel', () => {
  it('auto-runs with initial intent and renders result', async () => {
    render(
      <AgentPlannerChatPanel
        initialIntent="Build a support agent"
        conversationId={null}
        onConversationCreated={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('You are a support assistant.')).toBeInTheDocument();
    });
  });

  it('renders user message', async () => {
    render(
      <AgentPlannerChatPanel
        initialIntent="Build a support agent"
        conversationId={null}
        onConversationCreated={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Build a support agent')).toBeInTheDocument();
    });
  });

  it('loads history when conversationId is set', async () => {
    const { getPlannerConversation } = await import('../api/agents');
    (getPlannerConversation as any).mockResolvedValueOnce({
      id: 'conv-1',
      title: 'Test',
      messages: [
        { id: 'm1', conversation_id: 'conv-1', role: 'user', content: 'Loaded from history', message_type: 'message', created_at: '2026-01-01' },
        { id: 'm2', conversation_id: 'conv-1', role: 'assistant', content: 'History response', message_type: 'message', created_at: '2026-01-01' },
      ],
    });

    render(
      <AgentPlannerChatPanel
        conversationId="conv-1"
        onConversationCreated={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Loaded from history')).toBeInTheDocument();
    });
  });

  it('clears messages when conversationId becomes null', async () => {
    const { rerender } = render(
      <AgentPlannerChatPanel
        initialIntent="test"
        conversationId="conv-1"
        onConversationCreated={vi.fn()}
      />,
    );

    rerender(
      <AgentPlannerChatPanel
        conversationId={null}
        onConversationCreated={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.queryByText('Loaded from history')).not.toBeInTheDocument();
    });
  });
});
