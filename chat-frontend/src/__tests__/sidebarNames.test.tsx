import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AppSidebar, { MobileSidebarToggle } from '../components/layout/AppSidebar';
import { useAuthStore } from '../stores/authStore';
import { useUIStore } from '../stores/uiStore';

vi.mock('../api/jobPositions', () => ({ listJobPositions: vi.fn().mockResolvedValue({ job_positions: [], total: 0 }), getJobPosition: vi.fn() }));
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
  expect(screen.getByRole('complementary', { hidden: true })).toHaveClass('invisible');
  await userEvent.click(screen.getByRole('button', { name: 'Open the menu' }));
  expect(screen.getByRole('complementary')).not.toHaveClass('invisible');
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
