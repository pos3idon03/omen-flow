import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useLocation } from 'react-router-dom';
import AgentChatSidebar from '../components/agents/AgentChatSidebar';
import AgentPlannerSidebar from '../components/agents/AgentPlannerSidebar';
import Sidebar from '../components/layout/Sidebar';
import { deleteChatThread, deletePlannerConversation, listChatThreads, listPlannerConversations } from '../api/agents';
import { useUIStore } from '../stores/uiStore';

vi.mock('../api/agents', () => ({
  listChatThreads: vi.fn(), deleteChatThread: vi.fn().mockResolvedValue(undefined),
  listPlannerConversations: vi.fn(), deletePlannerConversation: vi.fn().mockResolvedValue(undefined),
}));
vi.mock('../components/channels/ChannelsSidebar', () => ({ default: () => null }));

beforeEach(() => {
  vi.clearAllMocks();
  useUIStore.setState({ sidebarOpen: false, toasts: [] });
});

describe.each([
  ['an agent', (props: object) => <AgentChatSidebar agentId="a" activeThreadId="1" {...props as never} />, deleteChatThread],
  ['the planner', (props: object) => <AgentPlannerSidebar activeConversationId="1" {...props as never} />, deletePlannerConversation],
])('the list of the chats with %s', (_who, list, remove) => {
  const [onSelect, onNewChat] = [vi.fn(), vi.fn()];
  beforeEach(() => {
    vi.mocked(listChatThreads).mockResolvedValue([
      { thread_id: '1', last_message: 'First' }, { thread_id: '2', last_message: 'Second' },
    ] as never);
    vi.mocked(listPlannerConversations).mockResolvedValue({
      conversations: [{ id: '1', title: 'First' }, { id: '2', title: 'Second' }], total: 2,
    } as never);
    [onSelect, onNewChat].forEach((f) => f.mockReset());
    render(list({ onSelect, onNewChat }));
  });
  const focused = () => document.activeElement as HTMLElement;

  it('is walked through with Tab, and a chat opens with Enter or Space', async () => {
    await screen.findByText('Second');
    for (const name of ['New Chat', 'First', 'Delete conversation: First', 'Second']) {
      await userEvent.tab();
      expect(focused()).toBe(screen.getByRole('button', { name }));
    }
    await userEvent.keyboard('{Enter}');
    await userEvent.keyboard(' ');
    expect(onSelect.mock.calls).toEqual([['2'], ['2']]);
  });

  it('says which chat is open', async () => {
    expect(await screen.findByRole('button', { name: 'First' })).toHaveAttribute('aria-current', 'true');
    expect(screen.getByRole('button', { name: 'Second' })).not.toHaveAttribute('aria-current');
  });

  it('deletes a chat without opening it', async () => {
    (await screen.findByRole('button', { name: 'Delete conversation: Second' })).focus();
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(screen.queryByText('Second')).not.toBeInTheDocument());
    expect(vi.mocked(remove).mock.calls[0]).toContain('2');
    expect(onSelect).not.toHaveBeenCalled();
    expect(onNewChat).not.toHaveBeenCalled();
  });
});

describe('a group of the collapsed menu', () => {
  const Path = () => <output>{useLocation().pathname}</output>;
  const group = () => screen.getByRole('button', { name: 'LLM Hub' });
  const links = () => screen.queryAllByRole('link', { name: /^LLM/ });
  beforeEach(() => { render(<MemoryRouter><Sidebar /><Path /></MemoryRouter>); });

  it('opens with a key, and its links are the next stops of Tab', async () => {
    expect(links()).toHaveLength(0);
    act(() => group().focus());
    expect(group()).toHaveAttribute('aria-expanded', 'false');
    await userEvent.keyboard('{Enter}');
    expect(group()).toHaveAttribute('aria-expanded', 'true');
    await userEvent.tab();
    await userEvent.tab();
    expect(document.activeElement).toBe(screen.getByRole('link', { name: 'LLM Configs' }));
    await userEvent.keyboard('{Enter}');
    expect(screen.getByText('/llm-configs')).toBeInTheDocument();
    expect(links()).toHaveLength(0);
  });

  it('closes with the same key, with Escape, and when the focus goes on', async () => {
    act(() => group().focus());
    await userEvent.keyboard(' ');
    expect(links()).toHaveLength(3);
    await userEvent.keyboard(' ');
    expect(links()).toHaveLength(0);

    await userEvent.keyboard('{Enter}');
    await userEvent.tab();
    await userEvent.keyboard('{Escape}');
    expect(links()).toHaveLength(0);
    expect(document.activeElement).toBe(group());

    await userEvent.keyboard('{Enter}');
    await userEvent.tab({ shift: true });
    expect(links()).toHaveLength(0);
  });

  it('still opens under the mouse, and a click there does not close it', async () => {
    await userEvent.hover(group());
    expect(links()).toHaveLength(3);
    await userEvent.click(group());
    expect(links()).toHaveLength(3);
    await userEvent.unhover(group());
    expect(links()).toHaveLength(0);
  });
});
