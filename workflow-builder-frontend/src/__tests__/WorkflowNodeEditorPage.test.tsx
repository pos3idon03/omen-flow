import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import { updateNode } from '../api/nodes';
import { useWorkflowStore } from '../stores/workflowStore';
import { useUIStore } from '../stores/uiStore';
import { useToolStore } from '../stores/toolStore';
import { usePromptStore } from '../stores/promptStore';
import { useRAGStore } from '../stores/ragStore';
import { useChannelStore } from '../stores/channelStore';
import { useDepartmentStore } from '../stores/departmentStore';
import { useTemplateStore } from '../stores/templateStore';
import type { NodeResponse } from '../types/node';
import { asRole } from './asRole';

vi.mock('../api/nodes', () => ({
  updateNode: vi.fn().mockResolvedValue(undefined),
}));

const MOCK_AGENT_NODE: NodeResponse = {
  id: 'node-1',
  workflow_id: 'wf-1',
  node_type: 'agent',
  name: 'My Agent',
  description: 'Does agent stuff',
  config: { execution_mode: 'solo' },
  department_id: null,
};

const MOCK_ROUTER_NODE: NodeResponse = {
  id: 'node-2',
  workflow_id: 'wf-1',
  node_type: 'router',
  name: 'My Router',
  description: 'Routes things',
  config: { router_type: 'rule' },
  department_id: null,
};

function seedStores(nodes: NodeResponse[] = [MOCK_AGENT_NODE, MOCK_ROUTER_NODE]) {
  useWorkflowStore.setState({
    currentWorkflow: {
      id: 'wf-1',
      name: 'Test Workflow',
      description: 'Test',
      created_at: '2026-01-01T00:00:00Z',
      updated_at: null,
      nodes,
      edges: [],
      state_config: null,
      memory_config: null,
    },
    loading: false,
    error: null,
    workflows: [],
    fetchWorkflows: vi.fn(),
    fetchWorkflow: vi.fn().mockResolvedValue(undefined),
    createWorkflow: vi.fn(),
    updateWorkflow: vi.fn(),
    deleteWorkflow: vi.fn(),
    clearCurrent: vi.fn(),
  });
  useUIStore.setState({
    toasts: [],
    addToast: vi.fn(),
    removeToast: vi.fn(),
  });
  useToolStore.setState({
    tools: [],
    loading: false,
    error: null,
    fetchTools: vi.fn().mockResolvedValue(undefined),
    createTool: vi.fn(),
    updateTool: vi.fn(),
    deleteTool: vi.fn(),
    testConnection: vi.fn(),
  });
  usePromptStore.setState({
    prompts: [],
    loading: false,
    error: null,
    fetchPrompts: vi.fn().mockResolvedValue(undefined),
    createPrompt: vi.fn(),
    updatePrompt: vi.fn(),
    deletePrompt: vi.fn(),
  });
  useRAGStore.setState({
    stores: [],
    currentStore: null,
    loading: false,
    error: null,
    fetchStores: vi.fn().mockResolvedValue(undefined),
    fetchStore: vi.fn(),
    createStore: vi.fn(),
    deleteStore: vi.fn(),
  });
  useChannelStore.setState({
    channels: [],
    routingLogs: [],
    routingLogsTotal: 0,
    loading: false,
    error: null,
    fetchChannels: vi.fn().mockResolvedValue(undefined),
    createChannel: vi.fn(),
    updateChannel: vi.fn(),
    deleteChannel: vi.fn(),
  });
  useDepartmentStore.setState({
    departments: [],
    loading: false,
    error: null,
    fetchDepartments: vi.fn().mockResolvedValue(undefined),
    createDepartment: vi.fn(),
    updateDepartment: vi.fn(),
    deleteDepartment: vi.fn(),
  });
  useTemplateStore.setState({
    templates: [],
    loading: false,
    error: null,
    fetchTemplates: vi.fn().mockResolvedValue(undefined),
    uploadTemplate: vi.fn(),
    deleteTemplate: vi.fn(),
  });
}

function renderPage(nodeId: string, search = '') {
  return render(
    <MemoryRouter initialEntries={[`/workflows/wf-1/nodes/${nodeId}${search}`]}>
      <Routes>
        <Route
          path="/workflows/:workflowId/nodes/:nodeId"
          element={<WorkflowNodeEditorPage />}
        />
        <Route
          path="/workflows/:id"
          element={<div>Back to Workflow Canvas</div>}
        />
      </Routes>
    </MemoryRouter>,
  );
}

describe('WorkflowNodeEditorPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    asRole('Builder');
    seedStores();
  });

  it('renders the TopBar with node name and workflow name', () => {
    renderPage('node-1');
    expect(screen.getByText(/My Agent/)).toBeInTheDocument();
    expect(screen.getByText(/Test Workflow/)).toBeInTheDocument();
  });

  it('has the code open when the address asks for it', () => {
    seedStores([{ ...MOCK_AGENT_NODE, id: 'code', node_type: 'transformer', config: { transform_type: 'code' } }]);
    renderPage('code', '?tab=config&field=code');
    expect(screen.getByLabelText('Step code')).toBeInTheDocument();
  });

  it('opens at the tab of the address, and at the first one when there is no such tab', () => {
    const { unmount } = renderPage('node-1', '?tab=prompt');
    expect(screen.getByLabelText('Constraints')).toBeInTheDocument();
    unmount();
    renderPage('node-2', '?tab=prompt');
    expect(screen.getByLabelText('Name')).toHaveValue('My Router');
  });

  it.each([
    ['for every answer', 'node-1', null, true],
    ['for one answer', 'node-1', 'approved', false],
    ['to the end', 'end', null, false],
  ])('tells an Approval that may expire of an arrow that is followed anyway: %s', async (_which, target_id, condition, warns) => {
    const ask = { ...MOCK_AGENT_NODE, id: 'ask', node_type: 'human' as const, config: { expires_after_minutes: 60 } };
    seedStores([MOCK_AGENT_NODE, ask, { ...MOCK_AGENT_NODE, id: 'end', node_type: 'end' }]);
    const { currentWorkflow } = useWorkflowStore.getState();
    useWorkflowStore.setState({
      currentWorkflow: { ...currentWorkflow!, edges: [{ id: 'e', workflow_id: 'wf-1', source_id: 'ask', target_id, condition }] },
    });
    renderPage('ask');
    await userEvent.click(screen.getByRole('button', { name: 'Config' }));
    expect(screen.queryAllByText(/the next step still runs/)).toHaveLength(warns ? 1 : 0);
  });

  it('renders the Back to Workflow button', () => {
    renderPage('node-1');
    expect(screen.getByRole('button', { name: /Back to Workflow/ })).toBeInTheDocument();
  });

  it('renders agent tabs (General, LLM, Prompt, Skills, Templates, Config) for agent nodes', () => {
    renderPage('node-1');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'LLM' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Prompt' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Skills' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Templates / Artifacts' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
  });

  it('renders the test panel for agent nodes', () => {
    renderPage('node-1');
    expect(screen.getByText(/Send a test query/)).toBeInTheDocument();
  });

  it('renders router-specific tabs (General, Config only) for router nodes', () => {
    renderPage('node-2');
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Config' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'LLM' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Prompt' })).not.toBeInTheDocument();
  });

  it('does not render the test panel for non-agent nodes', () => {
    renderPage('node-2');
    expect(screen.queryByText(/Send a test query/)).not.toBeInTheDocument();
  });

  it('populates the name input with the node name', () => {
    renderPage('node-1');
    expect(screen.getByDisplayValue('My Agent')).toBeInTheDocument();
  });

  it('navigates back when Back to Workflow is clicked', async () => {
    const user = userEvent.setup();
    renderPage('node-1');
    await user.click(screen.getByRole('button', { name: /Back to Workflow/ }));
    expect(screen.getByText('Back to Workflow Canvas')).toBeInTheDocument();
  });

  it('shows loading spinner when workflow is not loaded yet', () => {
    useWorkflowStore.setState({
      currentWorkflow: null,
      loading: true,
    });
    renderPage('node-1');
    expect(screen.queryByRole('button', { name: 'General' })).not.toBeInTheDocument();
  });

  it.each([['semantic', 'rule'], ['classifier', 'rule'], ['plan', 'rule'], ['decision', 'decision']])(
    'saves a stored Decision of the kind %s as %s', async (router_type, saved) => {
      seedStores([{ ...MOCK_ROUTER_NODE, config: { router_type, rules: { a: 'b' } } }]);
      renderPage('node-2');
      await userEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
      expect(vi.mocked(updateNode).mock.calls[0][2].config).toEqual({ router_type: saved, rules: { a: 'b' } });
    },
  );
});
