import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentRolesTab from '../components/roles/AgentRolesTab';

vi.mock('../api/authAdmin', () => ({
  listUsersWithRoles: vi.fn(),
}));

vi.mock('../api/agentAccess', () => ({
  listAgentAccess: vi.fn(),
  syncUserAgentAccess: vi.fn(),
}));

vi.mock('../api/agents', () => ({
  listAgents: vi.fn(),
}));

import * as authAdmin from '../api/authAdmin';
import * as agentAccessApi from '../api/agentAccess';
import { listAgents } from '../api/agents';
import type { UserWithRole } from '../types/roles';
import type { AgentAccessRow } from '../api/agentAccess';
import { asRole } from './asRole';

const USERS: UserWithRole[] = [
  {
    id: 'u1',
    username: 'alice',
    email: 'alice@test.com',
    created_at: '2025-01-15T00:00:00Z',
    last_sign_in_at: null,
    assignment_id: 'a1',
    platform_role: 'SuperAdmin',
  },
  {
    id: 'u2',
    username: 'bob',
    email: 'bob@test.com',
    created_at: '2025-06-01T00:00:00Z',
    last_sign_in_at: null,
    assignment_id: 'a2',
    platform_role: 'Builder',
  },
  {
    id: 'u3',
    username: 'carol',
    email: 'carol@test.com',
    created_at: '2025-09-10T00:00:00Z',
    last_sign_in_at: null,
    assignment_id: 'a3',
    platform_role: 'Viewer',
  },
  {
    id: 'u4',
    username: 'dave',
    email: 'dave@test.com',
    created_at: '2026-01-05T00:00:00Z',
    last_sign_in_at: null,
    assignment_id: null,
    platform_role: null,
  },
];

const AGENT_GRANTS: AgentAccessRow[] = [
  {
    id: 'g1',
    user_id: 'u3',
    agent_id: 'agent-1',
    username: 'carol',
    email: 'carol@test.com',
    created_at: '2026-04-01T00:00:00Z',
  },
];

const AGENTS_RESPONSE = {
  agents: [
    {
      id: 'agent-1',
      name: 'Email Agent',
      description: 'Drafts emails',
      config: { skills: [], execution_mode: 'solo' },
    },
    {
      id: 'agent-2',
      name: 'Research Agent',
      description: 'Searches the web',
      config: { skills: [], execution_mode: 'deep_agent' },
    },
  ],
  total: 2,
};

describe('AgentRolesTab', () => {
  beforeEach(() => {
    asRole('Builder');
    vi.mocked(authAdmin.listUsersWithRoles).mockResolvedValue(USERS);
    vi.mocked(agentAccessApi.listAgentAccess).mockResolvedValue(AGENT_GRANTS);
    vi.mocked(listAgents).mockResolvedValue(AGENTS_RESPONSE as never);
  });

  it('renders all users with agent counts', async () => {
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('alice')).toBeInTheDocument();
    });

    expect(screen.getByText('bob')).toBeInTheDocument();
    expect(screen.getByText('carol')).toBeInTheDocument();
    expect(screen.getByText('dave')).toBeInTheDocument();
  });

  it('shows "All" badge for privileged roles', async () => {
    render(<AgentRolesTab />);

    await waitFor(() => {
      const allBadges = screen.getAllByText('All');
      expect(allBadges.length).toBe(2);
    });
  });

  it('shows agent count for non-privileged users', async () => {
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('1')).toBeInTheDocument();
    });

    expect(screen.getByText('0')).toBeInTheDocument();
  });

  it('shows dash for privileged user actions', async () => {
    render(<AgentRolesTab />);

    await waitFor(() => {
      const dashes = screen.getAllByText('—');
      expect(dashes.length).toBe(2);
    });
  });

  it('shows edit button for non-privileged users', async () => {
    render(<AgentRolesTab />);

    await waitFor(() => {
      const editButtons = screen.getAllByTitle('Edit agent access');
      expect(editButtons.length).toBe(2);
    });
  });

  it('opens edit modal with agent checkboxes', async () => {
    const user = userEvent.setup();
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('carol')).toBeInTheDocument();
    });

    const editButtons = screen.getAllByTitle('Edit agent access');
    await user.click(editButtons[0]);

    expect(screen.getByText('Agent Access — carol')).toBeInTheDocument();
    expect(screen.getByText('Email Agent')).toBeInTheDocument();
    expect(screen.getByText('Research Agent')).toBeInTheDocument();
  });

  it('pre-selects existing grants in modal', async () => {
    const user = userEvent.setup();
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('carol')).toBeInTheDocument();
    });

    const editButtons = screen.getAllByTitle('Edit agent access');
    await user.click(editButtons[0]);

    const checkboxes = screen.getAllByRole('checkbox');
    const emailAgentCheckbox = checkboxes.find(
      (cb) => cb.closest('label')?.textContent?.includes('Email Agent'),
    );
    expect(emailAgentCheckbox).toBeChecked();

    const researchCheckbox = checkboxes.find(
      (cb) => cb.closest('label')?.textContent?.includes('Research Agent'),
    );
    expect(researchCheckbox).not.toBeChecked();
  });

  it('calls syncUserAgentAccess on save', async () => {
    vi.mocked(agentAccessApi.syncUserAgentAccess).mockResolvedValue([]);
    const user = userEvent.setup();
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('carol')).toBeInTheDocument();
    });

    const editButtons = screen.getAllByTitle('Edit agent access');
    await user.click(editButtons[0]);

    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(agentAccessApi.syncUserAgentAccess).toHaveBeenCalledWith(
      'u3',
      [{ agent_id: 'agent-1', agent_name: 'Email Agent' }],
      'carol',
      'carol@test.com',
    );
  });

  it('renders About Agent Access info box', async () => {
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('About Agent Access')).toBeInTheDocument();
    });
  });

  it('shows error state on load failure', async () => {
    vi.mocked(authAdmin.listUsersWithRoles).mockRejectedValue(new Error('Network error'));
    render(<AgentRolesTab />);

    await waitFor(() => {
      expect(screen.getByText('Network error')).toBeInTheDocument();
    });
  });
});
