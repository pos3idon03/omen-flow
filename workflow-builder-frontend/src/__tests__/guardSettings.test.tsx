import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import SkillApprovalModal from '../components/modals/SkillApprovalModal';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import { updateNode } from '../api/nodes';
import apiClient from '../api/client';
import { useToolStore } from '../stores/toolStore';
import { useWorkflowStore } from '../stores/workflowStore';
import type { NodeType } from '../types/node';
import type { ToolResponse } from '../types/tool';
import { asRole } from './asRole';

vi.mock('../api/nodes', () => ({ updateNode: vi.fn().mockResolvedValue(undefined) }));

const tool = (id: string, name: string, source_tool: string): ToolResponse => ({
  id, name, source_tool, description: '', instructions: '', url: '', transport: 'http',
  has_api_key: false, tool_type: 'mcp', is_builtin: true, auth_method: 'none',
});
const TOOLS = [tool('w', 'Word', 'word_toolkit'), tool('g', 'Google Search', 'google_search')];

const onConfigChange = vi.fn();
const FIELDS = {
  name: 'N', description: '', onNameChange: vi.fn(), onDescriptionChange: vi.fn(),
  onConfigChange, onSave: vi.fn(), saving: false,
};

const FORMS = {
  agent: (config: Record<string, unknown>) => <AgentConfigTabs {...FIELDS} config={config} />,
  node: (config: Record<string, unknown>, nodeType: NodeType = 'agent') => (
    <WorkflowNodeConfigTabs
      {...FIELDS} config={config} mode="edit" nodeType={nodeType} departmentId="" onDepartmentChange={vi.fn()}
    />
  ),
};

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  vi.spyOn(apiClient, 'get').mockRejectedValue(new Error('offline'));
  useToolStore.setState({ tools: TOOLS, fetchTools: vi.fn().mockResolvedValue(undefined) });
});

describe.each(['agent', 'node'] as const)('guards of the %s form', (form) => {
  async function open(tab: string, config: Record<string, unknown>) {
    const user = userEvent.setup();
    render(<MemoryRouter>{FORMS[form](config)}</MemoryRouter>);
    await user.click(screen.getByRole('button', { name: tab }));
    return user;
  }

  it('offers no guard for a tool that runs at Google', async () => {
    const user = await open('Skills', { skills: ['w', 'g'] });
    for (const section of screen.getAllByRole('button', { name: /Enabled: / })) await user.click(section);
    expect(screen.getByRole('button', { name: 'Guard settings of Word' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Google Search/ })).not.toBeInTheDocument();
  });

  it('can turn off a saved guard on such a tool', async () => {
    const user = await open('Skills', {
      skills: ['w', 'g'], skill_approval_configs: { g: { enabled: true }, w: { enabled: true } },
    });
    for (const section of screen.getAllByRole('button', { name: /Enabled: / })) await user.click(section);
    await user.click(screen.getByRole('button', { name: 'Turn off the guard of Google Search' }));
    expect(onConfigChange.mock.calls.at(-1)![0].skill_approval_configs).toEqual({ w: { enabled: true } });
  });

  it('lists the selected tools of a deep agent for approval', async () => {
    const user = await open('Config', { execution_mode: 'deep_agent', skills: ['w', 'g'] });
    const group = screen.getByRole('group', { name: 'Tools Requiring Approval' });
    expect(within(group).queryByText('Google Search')).not.toBeInTheDocument();
    await user.click(within(group).getByRole('button', { name: 'Word', pressed: false }));
    expect(onConfigChange.mock.calls.at(-1)![0].deep_agent_config.interrupt_tools).toEqual(['w']);
  });

  it('can take a stored tool off that list', async () => {
    const user = await open('Config', {
      execution_mode: 'deep_agent', skills: ['w'], deep_agent_config: { interrupt_tools: ['g', 'gone'] },
    });
    const group = screen.getByRole('group', { name: 'Tools Requiring Approval' });
    expect(within(group).getByRole('button', { name: 'gone', pressed: true })).toBeInTheDocument();
    await user.click(within(group).getByRole('button', { name: 'Google Search', pressed: true }));
    expect(onConfigChange.mock.calls.at(-1)![0].deep_agent_config.interrupt_tools).toEqual(['gone']);
  });

  it('says when the limit is not used', async () => {
    await open('Config', { execution_mode: 'solo' });
    expect(screen.getByText('Not used when a supervisor plans the steps.')).toBeInTheDocument();
  });

  it('cannot be saved without the Builder role', async () => {
    asRole('Viewer');
    await open('Config', {});
    expect(screen.queryByRole('button', { name: /save|update/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Builder role/)).toBeInTheDocument();
  });
});

describe('the supervisor', () => {
  it('points to the human step instead of the gate', async () => {
    const user = userEvent.setup();
    render(FORMS.node({ gate_config: { enabled: true } }, 'supervisor'));
    await user.click(screen.getByRole('button', { name: 'Config' }));
    expect(screen.queryByText(/Gate:/)).not.toBeInTheDocument();
    expect(screen.getByText(/add a Human step/i)).toBeInTheDocument();
  });

  it('drops a saved gate on the next save', async () => {
    const user = userEvent.setup();
    useWorkflowStore.setState({
      currentWorkflow: {
        id: 'wf', name: 'W', description: '', created_at: '', updated_at: null, edges: [],
        state_config: null, memory_config: null,
        nodes: [{
          id: 'n', workflow_id: 'wf', node_type: 'supervisor', name: 'Boss', description: '',
          config: { max_iterations: 4, gate_config: { enabled: true } }, department_id: null,
        }],
      } as never,
      fetchWorkflow: vi.fn().mockResolvedValue(undefined),
    });
    render(
      <MemoryRouter initialEntries={['/w/wf/n/n']}>
        <Routes><Route path="/w/:workflowId/n/:nodeId" element={<WorkflowNodeEditorPage />} /></Routes>
      </MemoryRouter>,
    );
    await user.click(screen.getByRole('button', { name: /update|save/i }));
    expect(vi.mocked(updateNode).mock.calls[0][2].config).toEqual({ max_iterations: 4 });
  });
});

it('says what a guard does', () => {
  render(<SkillApprovalModal open onClose={vi.fn()} toolName="Word" value={{ enabled: false }} onChange={vi.fn()} />);
  expect(screen.getByText(
    'Every use of these tools waits for a reviewer. A few tools of this app that only read, such as web search, run without asking.',
  )).toBeInTheDocument();
  expect(screen.queryByText(/write actions/i)).not.toBeInTheDocument();
});
