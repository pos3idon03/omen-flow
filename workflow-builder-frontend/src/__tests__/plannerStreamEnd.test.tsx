import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import { savePlannerMessage, streamAgentPlanner } from '../api/agents';
import type { AgentPlannerStreamEvent } from '../types/agent';

vi.mock('../api/agents', () => ({
  streamAgentPlanner: vi.fn(), getPlannerConversation: vi.fn().mockResolvedValue({ messages: [] }),
  savePlannerMessage: vi.fn().mockResolvedValue({}), createPlannerConversation: vi.fn().mockResolvedValue({ id: 'c' }),
}));

const NOT_KNOWN = /The connection ended before the server said how this ended/;
const CHOOSE: AgentPlannerStreamEvent = {
  type: 'awaiting_tool_selection', message: 'Pick tools', planner_analysis: {}, recommended_tools: [{ name: 'Alpha', reason: 'r' }],
};
/** As the page does: it takes the conversation that the panel makes. */
function Page() {
  const [id, setId] = useState<string | null>(null);
  return <AgentPlannerChatPanel initialIntent="Build an agent" conversationId={id} onConversationCreated={setId} />;
}

let send: (event: AgentPlannerStreamEvent) => void;
let fail: (err: Error) => void;
let end: () => void;

beforeEach(() => {
  vi.mocked(streamAgentPlanner).mockImplementation((_request, onEvent, onError, onDone) => {
    [send, fail, end] = [onEvent, onError, onDone];
    return new AbortController();
  });
  render(<Page />);
});

const gets = (...events: AgentPlannerStreamEvent[]) => act(async () => {
  events.forEach((event) => send(event));
  end();
});

describe('a stream of the planner', () => {
  it('that ends without a last event is called so', async () => {
    await gets({ type: 'phase_start', phase: 'analysis' });
    expect(screen.getByText(NOT_KNOWN)).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toBeEnabled();
  });

  it('is called so also when the choice of tools was sent', async () => {
    await gets(CHOOSE);
    expect(screen.queryByText(NOT_KNOWN)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Generate prompt' }));
    await gets({ type: 'phase_start', phase: 'synthesis' });
    // Below the choice, where the person looks. It is no answer of the planner, so it is not saved as one.
    const note = screen.getByRole('alert');
    expect(note).toHaveTextContent(NOT_KNOWN);
    const choice = screen.getByRole('button', { name: 'Generate prompt' });
    expect(choice.compareDocumentPosition(note)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(vi.mocked(savePlannerMessage).mock.calls.flat().join()).not.toMatch(NOT_KNOWN);
    await userEvent.click(choice);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each([
    ['a result', { type: 'result', content: 'The prompt' }], ['an error', { type: 'error', content: 'No model' }], ['done', { type: 'done' }],
  ] as [string, AgentPlannerStreamEvent][])('that ended with %s is not, also when the connection drops then', async (_what, event) => {
    await act(async () => {
      send(event);
      fail(new TypeError('Failed to fetch'));
    });
    expect(screen.queryByText(NOT_KNOWN)).not.toBeInTheDocument();
    expect(screen.queryByText(/Failed to fetch/)).not.toBeInTheDocument();
  });
});
