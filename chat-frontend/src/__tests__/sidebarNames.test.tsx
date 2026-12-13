import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AppSidebar, { MobileSidebarToggle } from '../components/layout/AppSidebar';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { useUIStore } from '../stores/uiStore';
import { CONVERSATION } from './chatPage';

vi.mock('../api/jobPositions', () => ({
  listJobPositions: vi.fn().mockResolvedValue({ job_positions: [{ id: 'jp', name: 'Analyst', icon: null, icon_color: null }], total: 1 }),
  getJobPosition: vi.fn(),
}));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }), resolveApproval: vi.fn() }));

const before = useUIStore.getState();
beforeEach(() => useAuthStore.setState({ user: { id: 'u1', username: 'ann', email: 'ann@test.com', platform_role: null, workflow_access: [] } }));
afterEach(() => useUIStore.setState(before));

const show = (sidebarOpen: boolean, isMobile: boolean) => {
  useUIStore.setState({ sidebarOpen, isMobile });
  render(<MemoryRouter><MobileSidebarToggle /><AppSidebar /></MemoryRouter>);
};

it('names the buttons that open and close the menu on a phone', async () => {
  show(false, true);
  expect(screen.getByRole('dialog', { name: 'Menu', hidden: true })).toHaveClass('invisible');
  await userEvent.click(screen.getByRole('button', { name: 'Open the menu' }));
  expect(screen.getByRole('dialog', { name: 'Menu' })).not.toHaveClass('invisible');
  await userEvent.click(screen.getByRole('button', { name: 'Close the menu' }));
  expect(useUIStore.getState().sidebarOpen).toBe(false);
});

it('names the buttons of the collapsed sidebar', async () => {
  show(false, false);
  const account = screen.getByRole('button', { name: 'Account of ann' });
  expect(account).toHaveAttribute('aria-expanded', 'false');
  await userEvent.click(screen.getByRole('button', { name: 'Expand the sidebar' }));
  expect(screen.getByRole('button', { name: 'Collapse the sidebar' })).toBeInTheDocument();
});

describe('the menu on a phone, which lies over the page', () => {
  const press = async (name: string | RegExp, role = 'button') => userEvent.click(await screen.findByRole(role, { name }));
  const isOpen = () => useUIStore.getState().sidebarOpen;

  beforeEach(() => useChatStore.setState({
    conversations: [{ ...CONVERSATION, title: 'A memo at work', messages: [{ id: 'm', role: 'user', content: 'x', timestamp: 'x' }] }],
    runningConversationIds: new Set([CONVERSATION.id]),
  }));
  afterEach(() => useChatStore.getState().clearAll());

  it.each([['Home', 'link'], [/Approvals/, 'link'], ['Threads', 'link'], ['Analyst', 'button'], ['A memo at work', 'button']])(
    'closes when %s is opened', async (name, role) => {
      show(true, true);
      await press(name, role);
      expect(isOpen()).toBe(false);
    });

  it.each(['Settings', 'Logout'])('closes when %s is pressed', async (name) => {
    show(true, true);
    await press('Account of ann');
    expect(isOpen()).toBe(true);
    await press(name);
    expect(isOpen()).toBe(false);
  });

  it('stays open beside the page on a wide screen', async () => {
    show(true, false);
    await press('Threads', 'link');
    await press('Analyst');
    expect(isOpen()).toBe(true);
  });
});
