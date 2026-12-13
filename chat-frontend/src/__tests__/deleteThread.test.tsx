import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ThreadsPage from '../pages/ThreadsPage';
import { useChatStore } from '../stores/chatStore';
import { useAuthStore } from '../stores/authStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { useUIStore } from '../stores/uiStore';

const { deleteDeep, deleteOnServer, thread } = vi.hoisted(() => ({
  deleteDeep: vi.fn(),
  deleteOnServer: vi.fn(),
  thread: (id: string, kind: 'chat' | 'deep_agent', title: string) => ({
    id, kind, title, query: `asked: ${title}`, created_at: '2026-04-25T10:00:00Z', job_role_name: 'Analyst',
    conversation_type: kind === 'chat' ? 'agent' : 'deep_agent', entity_name: title,
  }),
}));

vi.mock('../api/history', async () => ({
  ...(await import('./chatServer')).history,
  listThreads: vi.fn().mockResolvedValue({
    threads: [thread('c1', 'chat', 'Tender search'), thread('da-1', 'deep_agent', 'Plan for lunch')],
    total: 2, has_more: false,
  }),
  deleteConversation: deleteOnServer,
}));
vi.mock('../api/deepAgent', () => ({ deleteDeepAgentConversation: deleteDeep }));

const page = () => render(<MemoryRouter><ThreadsPage /></MemoryRouter>);
const toasts = () => useUIStore.getState().toasts.map((t) => t.message).join(' | ');
const rejected = (status: number) => Object.assign(new Error('refused'), { status });

describe('deleting a thread that fails', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useUIStore.setState({ toasts: [] });
    useWorkflowStore.setState({ fetchLLMConfigs: vi.fn() });
    useAuthStore.setState({ user: { id: 'u1', username: 'ann', email: 'a@x.io', platform_role: 'admin', workflow_access: [] } as never });
    useChatStore.setState({
      conversations: [{ id: 'c1', title: 'Tender search', mode: 'auto', messages: [], createdAt: '2026-04-25T10:00:00Z' }],
    });
  });

  it('keeps a planner thread and says so', async () => {
    deleteDeep.mockRejectedValue(rejected(500));
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Plan for lunch' }));
    await waitFor(() => expect(toasts()).toMatch(/could not be deleted/i));
    expect(screen.getByText('Plan for lunch')).toBeInTheDocument();
  });

  it('keeps a chat thread, in the list and in the store, and says so', async () => {
    deleteOnServer.mockRejectedValue(rejected(500));
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Tender search' }));
    await waitFor(() => expect(toasts()).toMatch(/could not be deleted/i));
    expect(screen.getByText('Tender search')).toBeInTheDocument();
    expect(useChatStore.getState().conversations.map((c) => c.id)).toEqual(['c1']);
  });

  it('removes a thread that works, and a thread the server does not know any more', async () => {
    deleteOnServer.mockRejectedValue(rejected(404));
    deleteDeep.mockResolvedValue(undefined);
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Tender search' }));
    await waitFor(() => expect(screen.queryByText('Tender search')).toBeNull());
    await userEvent.click(screen.getByRole('button', { name: 'Delete Plan for lunch' }));
    await waitFor(() => expect(screen.queryByText('Plan for lunch')).toBeNull());
    expect(toasts()).toBe('');
  });
});
