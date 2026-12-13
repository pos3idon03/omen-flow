import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, render, screen, within, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RolesManagement from '../components/roles/RolesManagement';
import { useRolesStore } from '../stores/rolesStore';
import * as authAdmin from '../api/authAdmin';

vi.mock('../api/authAdmin', () => ({
  listPlatformRoles: vi.fn(),
  listWorkflowRoles: vi.fn(),
  listUsers: vi.fn(),
  listUsersWithRoles: vi.fn(),
  syncWorkflowAccess: vi.fn(),
  createPlatformRole: vi.fn(),
  updatePlatformRole: vi.fn(),
  deletePlatformRole: vi.fn(),
  createWorkflowRole: vi.fn(),
  updateWorkflowRole: vi.fn(),
  deleteWorkflowRole: vi.fn(),
  createUser: vi.fn(),
  deleteUser: vi.fn(),
  resetPassword: vi.fn(),
  resetMfa: vi.fn(),
}));

vi.mock('../stores/workflowStore', () => ({
  useWorkflowStore: (sel: (s: unknown) => unknown) =>
    sel({
      workflows: [
        { id: 'wf-1', name: 'Email Classifier' },
        { id: 'wf-2', name: 'Support Bot' },
      ],
      fetchWorkflows: vi.fn(),
    }),
}));

vi.mock('../api/agentAccess', () => ({
  listAgentAccess: vi.fn().mockResolvedValue([]),
  syncUserAgentAccess: vi.fn(),
}));

vi.mock('../api/agents', () => ({
  listAgents: vi.fn().mockResolvedValue({ agents: [], total: 0 }),
}));

import * as operationalRolesApi from '../api/operationalRoles';
import { asRole } from './asRole';

vi.mock('../api/operationalRoles', () => ({
  listOperationalRoles: vi.fn().mockResolvedValue([]),
  createOperationalRole: vi.fn(),
  deleteOperationalRole: vi.fn(),
  updateOperationalRole: vi.fn(),
  addMember: vi.fn(),
  removeMember: vi.fn(),
  removeUserFromAllRoles: vi.fn(),
}));

function resetStore() {
  useRolesStore.setState({
    operationalRoles: [],
    loading: false,
  });
}

function getModalContainer(titleText: string): HTMLElement {
  const heading = screen.getByText(titleText);
  const modal = heading.closest('[class*="bg-spotify-darkgray"]')!;
  return modal as HTMLElement;
}

const USERS_WITH_ROLES: authAdmin.UserWithRole[] = [
  {
    id: 'u1',
    username: 'alice',
    email: 'alice@test.com',
    created_at: '2025-01-15T00:00:00Z',
    last_sign_in_at: '2026-03-20T10:00:00Z',
    assignment_id: 'a1',
    platform_role: 'SuperAdmin',
  },
  {
    id: 'u2',
    username: 'bob',
    email: 'bob@test.com',
    created_at: '2025-06-01T00:00:00Z',
    last_sign_in_at: '2026-03-18T08:30:00Z',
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

describe('RolesManagement', () => {
  beforeEach(() => {
    asRole('Admin');
    resetStore();
    vi.mocked(authAdmin.listPlatformRoles).mockResolvedValue([]);
    vi.mocked(authAdmin.listWorkflowRoles).mockResolvedValue([]);
    vi.mocked(authAdmin.listUsersWithRoles).mockResolvedValue(USERS_WITH_ROLES);
  });

  it('renders heading and all four tabs', () => {
    render(<RolesManagement />);
    expect(screen.getByText('Roles Management')).toBeInTheDocument();
    expect(screen.getByText('Platform Roles')).toBeInTheDocument();
    expect(screen.getByText('Workflow Roles')).toBeInTheDocument();
    expect(screen.getByText('Agent Roles')).toBeInTheDocument();
    expect(screen.getByText('Operational Roles')).toBeInTheDocument();
  });

  it('shows Platform Roles tab by default', async () => {
    render(<RolesManagement />);
    expect(await screen.findByText('Platform Role Assignments')).toBeInTheDocument();
  });

  it('switches to Workflow Roles tab on click', async () => {
    const user = userEvent.setup();
    render(<RolesManagement />);

    await user.click(screen.getByText('Workflow Roles'));
    expect(await screen.findByText('Workflow Access')).toBeInTheDocument();
  });

  it('switches to Agent Roles tab on click', async () => {
    const user = userEvent.setup();
    render(<RolesManagement />);

    await user.click(screen.getByText('Agent Roles'));
    expect(await screen.findByText('Agent Access')).toBeInTheDocument();
  });

  it('switches to Operational Roles tab on click', async () => {
    const user = userEvent.setup();
    render(<RolesManagement />);

    await user.click(screen.getByText('Operational Roles'));
    expect(screen.getByText('About Operational Roles')).toBeInTheDocument();
  });

  describe('Platform Roles – collapsible sections', () => {
    it('renders collapsible sections for each role group', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getAllByText('SuperAdmin').length).toBeGreaterThanOrEqual(1);
      });

      expect(screen.getAllByText('Builder').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Viewer').length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText('No role assigned')).toBeInTheDocument();
    });

    it('shows user count for each section', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        const counts = screen.getAllByText('1 user');
        expect(counts.length).toBeGreaterThanOrEqual(1);
      });
    });

    it('shows users within expanded sections', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      expect(screen.getByText('bob')).toBeInTheDocument();
      expect(screen.getByText('carol')).toBeInTheDocument();
      expect(screen.getByText('dave')).toBeInTheDocument();
    });

    it('shows "No role assigned" section for unassigned users', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('No role assigned')).toBeInTheDocument();
      });

      expect(screen.getByText('dave')).toBeInTheDocument();
    });

    it('shows "Assign Role" button for users without a role', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('Assign Role')).toBeInTheDocument();
      });
    });

    it('collapses a section when header is clicked', async () => {
      const user = userEvent.setup();
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const superAdminHeaders = screen.getAllByText('SuperAdmin');
      const headerButton = superAdminHeaders[0].closest('button')!;
      await user.click(headerButton);

      expect(screen.queryByText('alice')).not.toBeInTheDocument();
    });

    it('renders table column headers in each section', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const usernameHeaders = screen.getAllByText('Username');
      expect(usernameHeaders.length).toBeGreaterThanOrEqual(1);

      const emailHeaders = screen.getAllByText('Email');
      expect(emailHeaders.length).toBeGreaterThanOrEqual(1);

      const registeredHeaders = screen.getAllByText('Registered');
      expect(registeredHeaders.length).toBeGreaterThanOrEqual(1);

      const lastLoginHeaders = screen.getAllByText('Last Login');
      expect(lastLoginHeaders.length).toBeGreaterThanOrEqual(1);

      const actionsHeaders = screen.getAllByText('Actions');
      expect(actionsHeaders.length).toBeGreaterThanOrEqual(1);
    });

    it('renders reset password icon for users with roles', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const resetButtons = screen.getAllByTitle('Reset password');
      expect(resetButtons.length).toBeGreaterThanOrEqual(1);
    });

    it('renders reset MFA icon for all users', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const resetMfaButtons = screen.getAllByTitle('Reset MFA');
      expect(resetMfaButtons.length).toBeGreaterThanOrEqual(1);
    });

    it('calls resetMfa API when confirmed', async () => {
      vi.mocked(authAdmin.resetMfa).mockResolvedValue({
        detail: 'MFA has been reset',
        email: 'alice@test.com',
      });
      vi.spyOn(window, 'confirm').mockReturnValue(true);
      vi.spyOn(window, 'alert').mockImplementation(() => {});

      const user = userEvent.setup();
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const resetMfaButtons = screen.getAllByTitle('Reset MFA');
      await user.click(resetMfaButtons[0]);

      expect(authAdmin.resetMfa).toHaveBeenCalledWith('u1');
    });

    it('opens Add User modal with username and email fields', async () => {
      const user = userEvent.setup();
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const addButtons = screen.getAllByText('Add User');
      await user.click(addButtons[0]);

      const addUserTexts = screen.getAllByText('Add User');
      const modalHeading = addUserTexts.find((el) => el.tagName === 'H2');
      expect(modalHeading).toBeInTheDocument();
      expect(screen.getByLabelText('Username')).toBeInTheDocument();
      expect(screen.getByLabelText('Email')).toBeInTheDocument();
      expect(screen.queryByLabelText('Role')).not.toBeInTheDocument();
    });

    it('calls createUser API when Add User form is submitted', async () => {
      vi.mocked(authAdmin.createUser).mockResolvedValue({
        id: 'u5',
        username: 'eve',
        email: 'eve@test.com',
      });

      const user = userEvent.setup();
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const addButtons = screen.getAllByText('Add User');
      await user.click(addButtons[0]);

      await user.type(screen.getByLabelText('Username'), 'eve');
      await user.type(screen.getByLabelText('Email'), 'eve@test.com');
      await user.click(screen.getByRole('button', { name: 'Add' }));

      expect(authAdmin.createUser).toHaveBeenCalledWith({
        username: 'eve',
        email: 'eve@test.com',
      });
    });

    it('renders delete user button for all users', async () => {
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const deleteButtons = screen.getAllByTitle('Delete user');
      expect(deleteButtons.length).toBeGreaterThanOrEqual(1);
    });

    it('calls deleteUser API when delete is confirmed', async () => {
      vi.mocked(authAdmin.deleteUser).mockResolvedValue(undefined);
      vi.mocked(operationalRolesApi.removeUserFromAllRoles).mockResolvedValue(undefined);
      vi.spyOn(window, 'confirm').mockReturnValue(true);

      const user = userEvent.setup();
      render(<RolesManagement />);

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      const deleteButtons = screen.getAllByTitle('Delete user');
      await user.click(deleteButtons[0]);

      expect(operationalRolesApi.removeUserFromAllRoles).toHaveBeenCalledWith('u1');
      expect(authAdmin.deleteUser).toHaveBeenCalledWith('u1');
    });
  });

  describe('Workflow Roles – user-centric table', () => {
    it('shows all users with workflow columns', async () => {
      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Workflow Roles'));

      await waitFor(() => {
        expect(screen.getByText('alice')).toBeInTheDocument();
      });

      expect(screen.getByText('bob')).toBeInTheDocument();
      expect(screen.getByText('carol')).toBeInTheDocument();
      expect(screen.getByText('dave')).toBeInTheDocument();
    });

    it('shows "All" badge for privileged roles', async () => {
      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Workflow Roles'));

      await waitFor(() => {
        const allBadges = screen.getAllByText('All');
        expect(allBadges.length).toBeGreaterThanOrEqual(2);
      });
    });

    it('shows workflow count for non-privileged users', async () => {
      vi.mocked(authAdmin.listWorkflowRoles).mockResolvedValue([
        {
          id: 'wr1',
          user_id: 'u3',
          username: 'carol',
          email: 'carol@test.com',
          workflow_id: 'wf-1',
          workflow_name: 'Email Classifier',
          access_level: 'Executor',
        },
      ]);

      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Workflow Roles'));

      await waitFor(() => {
        expect(screen.getByText('1')).toBeInTheDocument();
      });
    });

    it('opens edit modal with workflow checkboxes', async () => {
      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Workflow Roles'));

      await waitFor(() => {
        expect(screen.getByText('carol')).toBeInTheDocument();
      });

      const editButtons = screen.getAllByTitle('Edit workflow access');
      await user.click(editButtons[0]);

      expect(screen.getByText('Workflow Access — carol')).toBeInTheDocument();
      expect(screen.getByText('Email Classifier')).toBeInTheDocument();
      expect(screen.getByText('Support Bot')).toBeInTheDocument();
    });
  });

  describe('Operational Roles CRUD', () => {
    it('shows empty state on Operational Roles tab', async () => {
      const user = userEvent.setup();
      render(<RolesManagement />);

      await user.click(screen.getByText('Operational Roles'));
      expect(screen.getByText('About Operational Roles')).toBeInTheDocument();
    });

    it('shows existing roles with member count', async () => {
      vi.mocked(operationalRolesApi.listOperationalRoles).mockResolvedValue([
        {
          id: 'or1',
          name: 'Finance Approval',
          description: 'Finance team approvers',
          members: [
            { id: 'm1', role_id: 'or1', user_id: 'u1', username: 'alice', email: 'alice@test.com' },
          ],
        },
      ]);
      useRolesStore.setState({
        operationalRoles: [
          {
            id: 'or1',
            name: 'Finance Approval',
            description: 'Finance team approvers',
            members: [
              { id: 'm1', role_id: 'or1', user_id: 'u1', username: 'alice', email: 'alice@test.com' },
            ],
          },
        ],
        loading: false,
      });

      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Operational Roles'));

      expect(screen.getByText('Finance Approval')).toBeInTheDocument();
      expect(screen.getByText('1 member')).toBeInTheDocument();
    });

    const ROLE = {
      id: 'or1', name: 'Finance Approval', description: '',
      members: [{ id: 'm1', role_id: 'or1', user_id: 'u1', username: 'alice', email: 'alice@test.com' }],
    };
    const refused = () => Object.assign(new Error('That is not allowed.'), { status: 409 });
    const lost = () => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' });

    async function openTab(roles = [ROLE]) {
      vi.mocked(operationalRolesApi.listOperationalRoles).mockResolvedValue(roles);
      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Operational Roles'));
      if (roles.length) await screen.findByText('Finance Approval');
      return user;
    }

    it('sends a new role once, also when "Create" is pressed twice', async () => {
      const user = await openTab();
      let answer!: (role: typeof ROLE) => void;
      const create = vi.mocked(operationalRolesApi.createOperationalRole);
      create.mockClear();
      create.mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
      await user.click(screen.getByRole('button', { name: 'Create Role' }));
      await user.type(screen.getByLabelText('Role Name'), 'Legal');
      await user.dblClick(screen.getByRole('button', { name: 'Create' }));
      expect(create).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('button', { name: 'Creating...' })).toBeDisabled();

      await act(async () => answer({ ...ROLE, id: 'or2', name: 'Legal', members: [] }));
      expect(screen.queryByLabelText('Role Name')).not.toBeInTheDocument();
      expect(screen.getByText('Legal')).toBeInTheDocument();
    });

    it('opens a role by keyboard, and says whether it is open', async () => {
      const user = await openTab();
      const header = screen.getByRole('button', { name: /^Finance Approval/ });
      expect(header).toHaveAttribute('aria-expanded', 'false');
      header.focus();
      await user.keyboard('{Enter}');
      expect(header).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByText('alice')).toBeInTheDocument();
      await user.keyboard(' ');
      expect(screen.queryByText('alice')).not.toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Delete Finance Approval' })).toBeInTheDocument();
    });

    it('shows that a role was not created, and keeps what was typed', async () => {
      const user = await openTab();
      vi.mocked(operationalRolesApi.createOperationalRole).mockRejectedValueOnce(refused());
      await user.click(screen.getByRole('button', { name: 'Create Role' }));
      await user.type(screen.getByLabelText('Role Name'), 'Legal');
      await user.click(screen.getByRole('button', { name: 'Create' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('That is not allowed.');
      expect(screen.getByLabelText('Role Name')).toHaveValue('Legal');

      await user.click(screen.getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('does not say that a role was not created when the connection was lost', async () => {
      const user = await openTab();
      vi.mocked(operationalRolesApi.createOperationalRole).mockRejectedValueOnce(lost());
      await user.click(screen.getByRole('button', { name: 'Create Role' }));
      await user.type(screen.getByLabelText('Role Name'), 'Legal');
      await user.click(screen.getByRole('button', { name: 'Create' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('The server may have received this');
    });

    it('shows that a role was not deleted, until a change succeeds', async () => {
      const user = await openTab();
      vi.mocked(operationalRolesApi.deleteOperationalRole).mockRejectedValueOnce(refused());
      await user.click(screen.getByTitle('Delete role'));
      expect(await screen.findByRole('alert')).toHaveTextContent('That is not allowed.');
      expect(screen.getByText('Finance Approval')).toBeInTheDocument();

      vi.mocked(operationalRolesApi.deleteOperationalRole).mockResolvedValueOnce(undefined);
      await user.click(screen.getByTitle('Delete role'));
      await waitFor(() => expect(screen.queryByText('Finance Approval')).not.toBeInTheDocument());
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('shows that a member was not removed', async () => {
      const user = await openTab();
      vi.mocked(operationalRolesApi.removeMember).mockRejectedValueOnce(refused());
      await user.click(screen.getByText('Finance Approval'));
      await user.click(screen.getByTitle('Remove alice'));
      expect(await screen.findByRole('alert')).toHaveTextContent('That is not allowed.');
      expect(screen.getByText('alice')).toBeInTheDocument();
    });

    it('shows that a member was not added, or that the users could not be loaded', async () => {
      const user = await openTab();
      vi.mocked(authAdmin.listUsers).mockResolvedValueOnce([{ id: 'u2', username: 'bob', email: 'bob@test.com' }] as never);
      vi.mocked(operationalRolesApi.addMember).mockRejectedValueOnce(refused());
      await user.click(screen.getByText('Finance Approval'));
      await user.click(screen.getByRole('button', { name: 'Add Member' }));
      await screen.findByRole('option', { name: /bob/ });
      await user.selectOptions(screen.getByLabelText('Select User'), 'u2');
      await user.click(screen.getByRole('button', { name: 'Add' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('That is not allowed.');
      expect(screen.getByLabelText('Select User')).toHaveValue('u2');

      await user.click(screen.getByRole('button', { name: 'Cancel' }));
      vi.mocked(authAdmin.listUsers).mockRejectedValueOnce(new Error('No users for now.'));
      await user.click(screen.getByRole('button', { name: 'Add Member' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('No users for now.');
    });

    it('does not say that there are no roles when they could not be loaded', async () => {
      vi.mocked(operationalRolesApi.listOperationalRoles).mockRejectedValueOnce(new Error('Not reachable.'));
      const user = userEvent.setup();
      render(<RolesManagement />);
      await user.click(screen.getByText('Operational Roles'));
      expect(await screen.findByRole('alert')).toHaveTextContent('Not reachable.');
      expect(screen.queryByText(/No operational roles defined yet/)).not.toBeInTheDocument();

      vi.mocked(operationalRolesApi.listOperationalRoles).mockResolvedValue([ROLE]);
      await user.click(screen.getByRole('button', { name: 'Try again' }));
      expect(await screen.findByText('Finance Approval')).toBeInTheDocument();
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });
});
