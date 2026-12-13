import { useState } from 'react';
import { expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import { streamAgentPlanner } from '../api/agents';

vi.mock('../api/agents', async (original) => ({
  ...(await original<typeof import('../api/agents')>()),
  streamAgentPlanner: vi.fn(),
  createPlannerConversation: vi.fn().mockResolvedValue({ id: 'c' }),
  getPlannerConversation: vi.fn().mockResolvedValue({ id: 'c', messages: [] }),
  savePlannerMessage: vi.fn().mockResolvedValue({}),
}));

/** As the page does: the conversation that the panel has begun is the one on the screen. */
function Page() {
  const [id, setId] = useState<string | null>(null);
  return <AgentPlannerChatPanel conversationId={id} onConversationCreated={setId} />;
}

it.each([[401, 'Build a support agent'], [500, '']])('a text that is refused with %s leaves "%s" in the box', async (status, left) => {
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(streamAgentPlanner).mockImplementation((_request, _onEvent, onError) => {
    setTimeout(() => onError(Object.assign(new Error('Refused'), { status })));
    return new AbortController();
  });
  render(<Page />);
  const box = screen.getByRole('textbox');
  await userEvent.type(box, 'Build a support agent{Enter}');
  expect(await screen.findByText('Refused')).toBeInTheDocument();
  await waitFor(() => expect(box).toHaveValue(left));
});
