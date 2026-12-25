import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import Sidebar from '../components/layout/Sidebar';
import { useUIStore } from '../stores/uiStore';
import { useAuthStore } from '../stores/authStore';
import { asRole } from './asRole';
import { AUTH_TOKEN_KEY } from '../constants/auth';

vi.mock('../components/channels/ChannelsSidebar', () => ({
  default: () => <div data-testid="channels-sidebar" />,
}));

function renderSidebar(route = '/observability') {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <Sidebar />
    </MemoryRouter>,
  );
}

describe('Sidebar', () => {
  beforeEach(() => {
    useUIStore.setState({ sidebarOpen: true, toasts: [] });
  });

  it('renders the OMEN AWB brand text when expanded', () => {
    renderSidebar();
    expect(screen.getByText('OMEN AWB')).toBeInTheDocument();
  });

  it('renders OMEN AWB as a link to /observability', () => {
    renderSidebar();
    const brandLink = screen.getByText('OMEN AWB');
    expect(brandLink.tagName).toBe('A');
    expect(brandLink).toHaveAttribute('href', '/observability');
  });

  it('renders OMEN AWB as its name', () => {
    renderSidebar();
    const brandEl = screen.getByText('OMEN AWB');
    expect(brandEl.className).toContain('font-semibold');
  });

  it('loads the page anew on sign out, so that no data of the person stays in the stores', async () => {
    const replace = vi.fn(() => expect(localStorage.getItem(AUTH_TOKEN_KEY)).toBeNull());
    vi.stubGlobal('location', { replace });
    try {
      useAuthStore.getState().setSession('token', { id: 'u1', username: 'ann', email: 'ann@test.com' } as never);
      renderSidebar();
      await userEvent.click(screen.getByRole('button', { name: 'Sign out' }));
      expect(replace).toHaveBeenCalledWith('/signin');
      expect(useAuthStore.getState().user).toBeNull();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('shows the connected apps to admins only', async () => {
    for (const [role, shown] of [['Builder', 0], ['Admin', 1]] as const) {
      asRole(role);
      const { unmount } = renderSidebar();
      await userEvent.click(screen.getByRole('button', { name: 'AI Automation' }));
      expect(screen.queryAllByRole('link', { name: 'Connected apps' })).toHaveLength(shown);
      unmount();
    }
  });

  describe('category headers', () => {
    it('renders all category headers as uppercase section labels', () => {
      renderSidebar();
      expect(screen.getByText('LLM Hub')).toBeInTheDocument();
      expect(screen.getByText('AI Automation')).toBeInTheDocument();
      expect(screen.getByText('AI Point of View')).toBeInTheDocument();
    });

    it('category headers have same styling as nav items with icon', () => {
      renderSidebar();
      const header = screen.getByText('LLM Hub').closest('button');
      expect(header?.className).toContain('font-medium');
      expect(header?.className).toContain('rounded-md');
    });

    it('renders LLM Hub children (collapsed by default)', () => {
      renderSidebar();
      const compareLink = screen.getByText('LLM Compare');
      expect(compareLink.closest('[class*="max-h-0"]')).toHaveClass('invisible');
      expect(screen.getByText('LLM Configs')).toBeInTheDocument();
      expect(screen.getByText('LLM Vendors')).toBeInTheDocument();
    });

    it('renders AI Automation children including Tools (collapsed by default)', () => {
      renderSidebar();
      const workflowsLink = screen.getByText('Workflows');
      expect(workflowsLink.closest('[class*="max-h-0"]')).toBeTruthy();
      expect(screen.getByText('Agents')).toBeInTheDocument();
      expect(screen.getByText('Job Positions')).toBeInTheDocument();
      expect(screen.getByText('Knowledge Graphs')).toBeInTheDocument();
      expect(screen.getByText('Prompts')).toBeInTheDocument();
      expect(screen.getByText('Tools')).toBeInTheDocument();
    });

    it('renders AI Point of View children (collapsed by default)', () => {
      renderSidebar();
      const obsLink = screen.getByText('Observability');
      expect(obsLink.closest('[class*="max-h-0"]')).toBeTruthy();
      expect(screen.getByText('MyCompany Office')).toBeInTheDocument();
      expect(screen.getByText('Simulator')).toBeInTheDocument();
    });
  });

  describe('standalone items', () => {
    it('renders Roles Management as standalone nav item', () => {
      renderSidebar();
      expect(screen.getByText('Roles Management')).toBeInTheDocument();
    });

    it('renders Settings as standalone nav item', () => {
      renderSidebar();
      expect(screen.getByText('Settings')).toBeInTheDocument();
    });

    it('renders Documentation as standalone nav item', () => {
      renderSidebar();
      expect(screen.getByText('Documentation')).toBeInTheDocument();
    });
  });

  describe('category collapse/expand', () => {
    it('categories are closed by default', () => {
      renderSidebar();
      const compareLink = screen.getByText('LLM Compare');
      expect(compareLink.closest('[class*="max-h-0"]')).toBeTruthy();
    });

    it('shows children when category is expanded', async () => {
      const user = userEvent.setup();
      renderSidebar();

      await user.click(screen.getByText('LLM Hub'));

      const compareLink = screen.getByText('LLM Compare');
      expect(compareLink.closest('[class*="max-h-96"]')).toBeTruthy();
      expect(screen.getByRole('button', { name: 'LLM Hub' })).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('button', { name: 'AI Automation' })).toHaveAttribute('aria-expanded', 'false');
    });

    it('hides children again when category is re-collapsed', async () => {
      const user = userEvent.setup();
      renderSidebar();

      const llmHubHeader = screen.getByText('LLM Hub');
      await user.click(llmHubHeader);
      await user.click(llmHubHeader);

      const compareLink = screen.getByText('LLM Compare');
      expect(compareLink.closest('[class*="max-h-0"]')).toBeTruthy();
    });

    it('expanding one category does not affect others', async () => {
      const user = userEvent.setup();
      renderSidebar();

      await user.click(screen.getByText('LLM Hub'));

      const automationChildren = screen.getByText('Workflows');
      expect(automationChildren.closest('[class*="max-h-0"]')).toBeTruthy();
    });
  });

  describe('collapsed sidebar', () => {
    beforeEach(() => {
      useUIStore.setState({ sidebarOpen: false, toasts: [] });
    });

    it('hides brand text when collapsed', () => {
      renderSidebar();
      expect(screen.queryByText('OMEN AWB')).not.toBeInTheDocument();
    });

    it('still names its buttons and links when collapsed', async () => {
      renderSidebar();
      expect(screen.getByRole('button', { name: 'Sign out' })).toBeInTheDocument();
      expect(screen.getByRole('link', { name: 'Approvals' })).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: 'Expand the sidebar' }));
      expect(screen.getByRole('button', { name: 'Collapse the sidebar' })).toBeInTheDocument();
    });

    it('hides nav item labels when collapsed', () => {
      renderSidebar();
      expect(screen.queryByText('Roles Management')).not.toBeInTheDocument();
      expect(screen.queryByText('Settings')).not.toBeInTheDocument();
    });

    it('renders category icon buttons with title attribute for tooltip', () => {
      renderSidebar();
      expect(screen.getByTitle('LLM Hub')).toBeInTheDocument();
      expect(screen.getByTitle('AI Automation')).toBeInTheDocument();
      expect(screen.getByTitle('AI Point of View')).toBeInTheDocument();
    });
  });

  describe('routing', () => {
    it('Workflows links to /workflows', () => {
      const user = userEvent.setup();
      renderSidebar();
      const workflowsLink = screen.getByText('Workflows').closest('a');
      expect(workflowsLink).toHaveAttribute('href', '/workflows');
    });
  });
});
