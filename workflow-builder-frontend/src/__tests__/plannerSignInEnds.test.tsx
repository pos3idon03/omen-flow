import { useState } from 'react';
import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import { startAgentPlanner } from '../api/agents';
import { withdrawRequest } from '../api/runs';

vi.mock('../api/agents');
vi.mock('../api/runs');

function Page() {
  const [id, setId] = useState<string | null>(null);
  return <AgentPlannerChatPanel conversationId={id} onConversationCreated={setId} />;
}

// With 500 the server can have begun, and may not say it here: then the text is not ready to be sent twice.
it.each([[401, 'Build a support agent'], [500, '']])('a text that is refused with %s leaves "%s" in the box', async (status, left) => {
  vi.mocked(startAgentPlanner).mockRejectedValue(Object.assign(new Error('Refused'), { status }));
  vi.mocked(withdrawRequest).mockRejectedValue(Object.assign(new Error('Not Found'), { status: 404 }));
  render(<Page />);
  const box = screen.getByRole('textbox');
  await userEvent.type(box, 'Build a support agent{Enter}');
  expect(await screen.findByRole('alert')).toHaveTextContent(status === 401 ? 'Refused' : /may have received this/);
  expect(box).toHaveValue(left);
});
