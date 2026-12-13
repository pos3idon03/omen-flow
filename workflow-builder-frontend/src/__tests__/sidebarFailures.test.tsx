import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';
import AgentPlannerSidebar from '../components/agents/AgentPlannerSidebar';
import { useUIStore } from '../stores/uiStore';

const api = vi.hoisted(() => ({
  listChatThreads: vi.fn(),
  deleteChatThread: vi.fn(),
  listPlannerConversations: vi.fn(),
  deletePlannerConversation: vi.fn(),
}));
vi.mock('../api/agents', () => api);

const toasts = () => useUIStore.getState().toasts.map((t) => t.message).join(' | ');
const chat = () => render(<AgentChatSidebar agentId="a1" activeThreadId={null} onSelect={vi.fn()} onNewChat={vi.fn()} />);
const planner = () => render(<AgentPlannerSidebar activeConversationId={null} onSelect={vi.fn()} onNewChat={vi.fn()} />);

beforeEach(() => {
  vi.resetAllMocks();
  useUIStore.setState({ toasts: [] });
});

describe.each([
  ['threads of an agent', chat, 'No threads yet', () => api.listChatThreads],
  ['conversations of the planner', planner, 'No conversations yet', () => api.listPlannerConversations],
])('the list of %s that could not be loaded', (_name, show, empty, list) => {
  it('says so, does not claim that it is empty, and loads again on "Try again"', async () => {
    list().mockRejectedValueOnce(new Error('down'));
    show();
    expect(await screen.findByText(/could not be loaded/i)).toBeInTheDocument();
    expect(screen.queryByText(empty)).toBeNull();

    list().mockResolvedValue(list() === api.listChatThreads ? [] : { conversations: [], total: 0 });
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText(empty)).toBeInTheDocument();
    expect(screen.queryByText(/could not be loaded/i)).toBeNull();
  });
});

describe('deleting a conversation of the planner that fails', () => {
  it('keeps the entry and says so', async () => {
    api.listPlannerConversations.mockResolvedValue({ conversations: [{ id: 'c1', title: 'Research' }], total: 1 });
    api.deletePlannerConversation.mockRejectedValue(new Error('server error'));
    planner();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete conversation: Research' }));
    await waitFor(() => expect(toasts()).toMatch(/could not be deleted/i));
    expect(screen.getByText('Research')).toBeInTheDocument();
  });
});
