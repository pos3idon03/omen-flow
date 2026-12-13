import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AppSidebar, { MobileSidebarToggle } from '../components/layout/AppSidebar';
import { useUIStore } from '../stores/uiStore';

vi.mock('../api/jobPositions', () => ({ listJobPositions: vi.fn().mockResolvedValue({ job_positions: [], total: 0 }) }));
vi.mock('../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }), resolveApproval: vi.fn(),
}));
vi.mock('../api/userTriggers', () => ({ getTriggerStatus: vi.fn().mockResolvedValue({ triggers: [] }) }));

const phone = () => render(<MemoryRouter><MobileSidebarToggle /><AppSidebar /></MemoryRouter>);

describe('the menu of a phone is a dialog', () => {
  beforeEach(() => useUIStore.setState({ isMobile: true, sidebarOpen: false }));

  it('takes the focus when it opens, and gives it back when it closes', async () => {
    const user = userEvent.setup();
    phone();
    const opener = screen.getByRole('button', { name: 'Open the menu' });
    await user.click(opener);
    expect(screen.getByRole('dialog', { name: 'Menu' })).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(useUIStore.getState().sidebarOpen).toBe(false);
    expect(opener).toHaveFocus();
  });

  it('keeps Tab inside', async () => {
    const user = userEvent.setup();
    phone();
    await user.click(screen.getByRole('button', { name: 'Open the menu' }));
    const inside = screen.getByRole('dialog', { name: 'Menu' });
    for (let i = 0; i < 25; i++) {
      await user.tab();
      expect(inside).toContainElement(document.activeElement as HTMLElement);
    }
    for (let i = 0; i < 25; i++) {
      await user.tab({ shift: true });
      expect(inside).toContainElement(document.activeElement as HTMLElement);
    }
  });
});
