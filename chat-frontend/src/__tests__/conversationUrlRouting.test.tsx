import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import ThreadsPage from '../pages/ThreadsPage';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { emptyPage } from './chatPage';
import { forget, history, records } from './chatServer';

const listThreads = vi.hoisted(() => vi.fn());
vi.mock('../api/history', async () => ({ ...(await import('./chatServer')).history, listThreads }));
vi.mock('../api/llm', () => ({ listLLMConfigs: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const saved = (id: string, title: string) => ({ id, title, mode: 'manual', created_at: '2026-01-01T10:00:00Z' });
const Address = () => <output>{useLocation().pathname}</output>;
const address = () => screen.getByRole('status', { name: '' }).textContent;

function open(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes><Route path="/threads/:conversationId?" element={<><Address /><ThreadsPage /></>} /></Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  Element.prototype.scrollIntoView = vi.fn();
  useAuthStore.setState({ user: { id: 'u1', username: 'ann', email: 'a@x.com', platform_role: 'Viewer', workflow_access: [] } });
  history.listConversations.mockResolvedValue([saved('c1', 'First'), saved('c2', 'Second')]);
  listThreads.mockResolvedValue({
    threads: ['c1', 'c2'].map((id) => ({
      id, title: `Title of ${id}`, entity_name: `Workflow of ${id}`, conversation_type: 'workflow', kind: 'chat', query: null,
      job_role_name: null, created_at: '2026-01-01T10:00:00Z',
    })),
    total: 2, has_more: false,
  });
  records.push({
    id: 'r', chat_id: 'c2', query: 'Write the memo', response: 'It is written.', order_number: 1, workflow_name: null,
    message_type: 'exchange', created_at: '2026-01-01T10:00:00Z', metadata: null,
  });
});

describe('the address of a conversation', () => {
  it('opens it, with its messages and its title, and without the list', async () => {
    open('/threads/c2');
    expect(await screen.findByText('It is written.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Title of c2' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Threads' })).not.toBeInTheDocument();
    expect(useChatStore.getState().activeConversationId).toBe('c2');
  });

  it('is reached from the list, and the list from it', async () => {
    open('/threads');
    await userEvent.click(await screen.findByText('Workflow of c2'));
    expect(await screen.findByText('It is written.')).toBeInTheDocument();
    expect(address()).toBe('/threads/c2');
    await userEvent.click(screen.getByRole('button', { name: 'Back to the threads' }));
    expect(screen.getByRole('heading', { name: 'Threads' })).toBeInTheDocument();
    expect(address()).toBe('/threads');
  });

  it('that is not of this person leads back to the list', async () => {
    // The list can be there before the conversations of this person are known.
    history.listConversations.mockImplementation(async () => {
      await new Promise((done) => setTimeout(done, 100));
      return [saved('c1', 'First'), saved('c2', 'Second')];
    });
    open('/threads/somebody-elses');
    expect(await screen.findByText('Workflow of c1')).toBeInTheDocument();
    await waitFor(() => expect(address()).toBe('/threads'));
    expect(history.fetchMessages).not.toHaveBeenCalled();
  });
});

it('a person without a role asks for nothing', async () => {
  useAuthStore.setState({ user: { id: 'u1', username: 'ann', email: 'a@x.com', platform_role: null, workflow_access: [] } });
  open('/threads');
  expect(screen.getByRole('heading', { name: 'Threads' })).toBeInTheDocument();
  expect(listThreads).not.toHaveBeenCalled();
  expect(history.listConversations).not.toHaveBeenCalled();
});
