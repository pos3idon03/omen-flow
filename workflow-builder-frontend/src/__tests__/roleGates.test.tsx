import type { ReactElement } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import DashboardPage from '../pages/DashboardPage';
import PromptsPage from '../pages/PromptsPage';
import ToolsPage from '../pages/ToolsPage';
import WorkflowEditorPage from '../pages/WorkflowEditorPage';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import NodeConfigPanel from '../components/editor/NodeConfigPanel';
import RolesManagement from '../components/roles/RolesManagement';
import VersionHistoryPanel from '../components/versioning/VersionHistoryPanel';
import { useAgentStore } from '../stores/agentStore';
import { useFlowStore } from '../stores/flowStore';
import { usePromptStore } from '../stores/promptStore';
import { useRolesStore } from '../stores/rolesStore';
import { useToolStore } from '../stores/toolStore';
import { useWorkflowStore } from '../stores/workflowStore';
import apiClient from '../api/client';
import { asRole } from './asRole';

vi.mock('../api/versions', () => ({
  listVersions: vi.fn().mockResolvedValue({
    versions: ['b', 'a'].map((sha) => ({
      sha, short_sha: sha, message: sha, author: null, timestamp: '2026-01-01T00:00:00Z',
    })),
  }),
  revertVersion: vi.fn(),
}));
vi.mock('../api/authAdmin', () => ({
  listUsersWithRoles: vi.fn().mockResolvedValue([
    { id: 'u', username: 'cleo', email: 'c@x.com', created_at: null, last_sign_in_at: null, assignment_id: 'a', platform_role: 'Viewer' },
  ]),
  listWorkflowRoles: vi.fn().mockResolvedValue([]),
  listUsers: vi.fn().mockResolvedValue([]),
}));
vi.mock('../api/agentAccess', () => ({ listAgentAccess: vi.fn().mockResolvedValue([]), syncUserAgentAccess: vi.fn() }));

const nothing = () => Promise.resolve();

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(apiClient, 'get').mockImplementation((url) =>
    url.startsWith('/agents') ? Promise.resolve({ data: { agents: [] } }) : Promise.reject(new Error('offline')));
  useAgentStore.setState({
    agents: [{ id: 'a', name: 'Helper', description: '', config: {}, department_id: null, created_at: null }] as never,
    loading: false, error: null, fetchAgents: nothing,
  });
  usePromptStore.setState({
    prompts: [{ id: 'p', name: 'Memo', role: '', task: '', constraints: '', structure: '' }] as never,
    loading: false, fetchPrompts: nothing,
  });
  useToolStore.setState({
    tools: [{
      id: 't', name: 'mine', description: '', instructions: '', source_tool: 'mine', url: '', transport: 'http',
      has_api_key: false, tool_type: 'mcp', is_builtin: false, auth_method: 'none',
    }],
    loading: false, fetchTools: nothing,
  });
  useWorkflowStore.setState({
    workflows: [{
      id: 'w', name: 'Flow', description: '', triggers: [], node_count: 1, edge_count: 0, created_at: '2026-01-01',
    }] as never,
    loading: false, error: null, fetchWorkflows: nothing,
  });
  useRolesStore.setState({
    operationalRoles: [{ id: 'r', name: 'Finance', description: '', members: [{ id: 'm', role_id: 'r', user_id: 'u', username: 'cleo', email: 'c@x.com' }] }],
    loading: false, fetchOperationalRoles: nothing,
  } as never);
});

const show = (page: ReactElement) => render(<MemoryRouter>{page}</MemoryRouter>);

const PAGES: [string, () => ReactElement, string[], string[]][] = [
  ['tools', () => <ToolsPage />,
    ['New Tool', 'Test Connection', 'Instructions Creator', 'Playground', 'Edit tool', 'Delete tool'], ['Version history']],
  ['prompts', () => <PromptsPage />,
    ['New Prompt', 'Duplicate prompt', 'Edit prompt', 'Delete prompt'], ['Version history']],
  ['agents', () => <AgentsPage />,
    ['Import', 'Plan with AI', 'Create Agent', 'Duplicate agent', 'Delete agent'], ['Open agent']],
  ['workflows', () => <DashboardPage />,
    ['Import', 'Plan with AI', 'New Workflow', 'Rename workflow', 'PII Guardrails', 'Schedule', 'Delete workflow'], ['Open workflow']],
];

describe.each(PAGES)('the %s page', (_name, page, changing, reading) => {
  it('offers changes to a builder', () => {
    asRole('Builder');
    show(page());
    for (const name of [...changing, ...reading]) expect(screen.getByRole('button', { name })).toBeInTheDocument();
  });

  it.each(['Viewer', null])('only shows for the role %s', (role) => {
    asRole(role);
    show(page());
    for (const name of changing) expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    for (const name of reading) expect(screen.getByRole('button', { name })).toBeInTheDocument();
  });
});

describe('a workflow', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
    useFlowStore.setState({ selectedNodeId: null, nodes: [], edges: [] });
    useWorkflowStore.setState({
      currentWorkflow: {
        id: 'w', name: 'Flow', description: '', created_at: '', updated_at: null, edges: [],
        state_config: null, memory_config: null,
        nodes: [{
          id: 'n', workflow_id: 'w', node_type: 'agent', name: 'Writer', description: '', config: {}, department_id: null,
        }],
      } as never,
      fetchWorkflow: nothing,
    });
  });

  const at = (path: string) => render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/workflows/:id" element={<WorkflowEditorPage />} />
        <Route path="/workflows/:workflowId/nodes/:nodeId" element={<WorkflowNodeEditorPage />} />
      </Routes>
    </MemoryRouter>,
  );

  it.each([['Builder', true], ['Viewer', false]])('offers the role %s to add nodes: %s', (role, can) => {
    asRole(role);
    at('/workflows/w');
    expect(!!screen.queryByRole('button', { name: /^Decision/ })).toBe(can);
    expect(!!screen.queryByRole('button', { name: 'Change with AI' })).toBe(can);
    expect(screen.getByRole('button', { name: 'Execute' })).toBeInTheDocument();
  });

  it.each([['Builder', true], ['Viewer', false]])('offers the role %s to test a node: %s', (role, can) => {
    asRole(role);
    at('/workflows/w/nodes/n');
    expect(!!screen.queryByText(/Send a test query/)).toBe(can);
    expect(screen.getByDisplayValue('Writer')).toBeInTheDocument();
  });
});

describe('a node', () => {
  beforeEach(() => {
    const apiData = { id: 'n', node_type: 'agent', name: 'Writer', description: '', config: {} };
    useFlowStore.setState({
      selectedNodeId: 'n', nodes: [{ id: 'n', position: { x: 0, y: 0 }, data: { apiData } }] as never,
    });
  });

  it('can be deleted by a builder only', () => {
    asRole('Builder');
    const { unmount } = show(<NodeConfigPanel onEditNode={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Delete' })).toBeInTheDocument();
    unmount();

    asRole('Viewer');
    show(<NodeConfigPanel onEditNode={vi.fn()} />);
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'View' })).toBeInTheDocument();
  });
});

describe('a version', () => {
  it.each([['Builder', 1], ['Viewer', 0]])('can be brought back by the role %s: %i', async (role, count) => {
    asRole(role);
    show(<VersionHistoryPanel open onClose={vi.fn()} entityType="prompt" entityId="p" entityName="Memo" />);
    expect(await screen.findAllByRole('button', { name: 'View changes' })).toHaveLength(2);
    expect(screen.queryAllByRole('button', { name: 'Revert to this version' })).toHaveLength(count);
  });
});

describe('roles', () => {
  const EDITS: [string, string[]][] = [
    ['Platform Roles', ['Add User', 'Edit role', 'Reset password', 'Reset MFA', 'Delete user']],
    ['Workflow Roles', ['Edit workflow access']],
    ['Operational Roles', ['Create Role', 'Delete role', 'Add Member', 'Remove cleo']],
  ];

  async function open(tab: string) {
    const user = userEvent.setup();
    show(<RolesManagement />);
    await user.click(screen.getByRole('button', { name: tab }));
    if (tab === 'Operational Roles') await user.click(screen.getByText('Finance'));
    expect((await screen.findAllByText('cleo'))[0]).toBeInTheDocument();
  }

  it.each(EDITS)('%s are changed by an administrator', async (tab, edits) => {
    asRole('Admin');
    await open(tab);
    for (const name of edits) expect(screen.getByRole('button', { name })).toBeInTheDocument();
  });

  it.each(EDITS)('%s cannot be changed by a builder', async (tab, edits) => {
    asRole('Builder');
    await open(tab);
    for (const name of edits) expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
  });

  it.each([['Builder', true], ['Viewer', false]])('agent access can be changed by the role %s: %s', async (role, can) => {
    asRole(role);
    await open('Agent Roles');
    await waitFor(() => expect(!!screen.queryByRole('button', { name: 'Edit agent access' })).toBe(can));
  });
});
