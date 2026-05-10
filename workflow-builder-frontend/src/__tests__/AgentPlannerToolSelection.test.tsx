import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';

const { streamMock } = vi.hoisted(() => ({ streamMock: vi.fn() }));

vi.mock('../api/agents', () => ({
  streamAgentPlanner: (
    request: unknown,
    onEvent: (event: Record<string, unknown>) => void,
    _onError: (err: Error) => void,
    onDone: () => void,
  ) => streamMock(request, onEvent, _onError, onDone),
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

describe('AgentPlannerChatPanel interactive tool selection', () => {
  beforeEach(() => {
    streamMock.mockClear();
  });

  it('shows tool checkboxes and runs synthesis after confirm', async () => {
    streamMock
      .mockImplementationOnce((request, onEvent, _e, onDone) => {
        expect(request).toMatchObject({
          intent: 'Build an agent',
          include_tool_recommendations: true,
        });
        expect((request as { planner_analysis?: unknown }).planner_analysis).toBeUndefined();
        onEvent({
          type: 'phase_done',
          phase: 'analysis',
        });
        onEvent({
          type: 'awaiting_tool_selection',
          message: 'Pick tools',
          planner_analysis: { logic_archetype: 'linear_processor', recommended_tools: [] },
          recommended_tools: [
            { name: 'Alpha Tool', reason: 'for testing' },
            { name: 'Beta Tool', reason: 'also' },
          ],
          analysis: {
            failure_points: [],
            logic_archetype: 'linear_processor',
            negative_constraints: [],
          },
        });
        onDone();
        return new AbortController();
      })
      .mockImplementationOnce((request, onEvent, _e, onDone) => {
        expect(request).toMatchObject({
          intent: 'Build an agent',
          planner_analysis: expect.any(Object),
          selected_tool_names: ['Beta Tool'],
        });
        onEvent({
          type: 'result',
          content: '## Final prompt',
          recommended_tools: [{ name: 'Beta Tool', reason: 'also' }],
        });
        onDone();
        return new AbortController();
      });

    render(
      <AgentPlannerChatPanel
        initialIntent="Build an agent"
        conversationId={null}
        onConversationCreated={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText('Confirm MCP tools')).toBeInTheDocument();
    });
    expect(screen.getByText('Alpha Tool')).toBeInTheDocument();

    const user = userEvent.setup();
    const alpha = screen.getByRole('checkbox', { name: /alpha tool/i });
    await user.click(alpha);
    await user.click(screen.getByRole('button', { name: /Generate prompt/i }));

    await waitFor(() => {
      expect(screen.getByText(/Final prompt/i)).toBeInTheDocument();
    });
    expect(streamMock).toHaveBeenCalledTimes(2);
  });
});
