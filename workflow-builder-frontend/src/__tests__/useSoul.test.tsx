import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AgentEditorPage from '../pages/AgentEditorPage';
import WorkflowEditorPage from '../pages/WorkflowEditorPage';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import apiClient from '../api/client';
import { useFlowStore } from '../stores/flowStore';
import { useUIStore } from '../stores/uiStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { asRole } from './asRole';

vi.mock('../components/editor/FlowCanvas', () => ({ default: () => null }));

const step = (id: string) => ({
  id, workflow_id: 'w', node_type: 'agent', name: `Step ${id}`, description: '', config: {}, department_id: null,
});
let agentConfig: Record<string, unknown>;
let state: Record<string, unknown>;

beforeEach(() => {
  vi.restoreAllMocks();
  asRole('Builder');
  agentConfig = {};
  state = {};
  useUIStore.setState({ toasts: [] });
  useFlowStore.setState({ nodes: [], edges: [], selectedNodeId: null });
  useWorkflowStore.setState({ currentWorkflow: null, loading: false, error: null });
  vi.spyOn(apiClient, 'get').mockImplementation((url) => {
    if (url === '/agents/a') {
      return Promise.resolve({ data: { id: 'a', name: 'Helper', description: '', config: agentConfig, department_id: null } });
    }
    if (url === '/workflows/w') {
      return Promise.resolve({ data: { id: 'w', name: 'Flow', description: '', nodes: [step('n')], edges: [], state, memory: {} } });
    }
    return Promise.reject(new Error('offline'));
  });
});

function show(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/agents/:id" element={<AgentEditorPage />} />
        <Route path="/workflows/:id" element={<WorkflowEditorPage />} />
        <Route path="/workflows/:workflowId/nodes/:nodeId" element={<WorkflowNodeEditorPage />} />
      </Routes>
    </MemoryRouter>,
  );
}
const soul = () => screen.findByRole('switch', { name: 'Use Soul' });

describe('the soul of an agent', () => {
  it.each([[{}, true], [{ use_soul: true }, true], [{ use_soul: false }, false]])('with %o is on: %s', async (config, isOn) => {
    agentConfig = config;
    show('/agents/a');
    expect(await soul()).toHaveAttribute('aria-checked', String(isOn));
  });

  it('is saved with the agent, and the rest of the config is kept', async () => {
    agentConfig = { execution_mode: 'solo', tool_ids: ['t'] };
    const put = vi.spyOn(apiClient, 'put').mockResolvedValue({ data: { id: 'a', name: 'Helper' } });
    const patch = vi.spyOn(apiClient, 'patch').mockResolvedValue({ data: { id: 'a', name: 'Helper' } });
    show('/agents/a');
    await userEvent.click(await soul());
    expect(await soul()).not.toBeChecked();
    const calls = () => [...put.mock.calls, ...patch.mock.calls];
    expect(calls()).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(calls()).toHaveLength(1));
    expect(calls()[0]).toEqual(['/agents/a', expect.objectContaining({
      config: expect.objectContaining({ execution_mode: 'solo', tool_ids: ['t'], use_soul: false }),
    })]);
  });

  it('cannot be saved by a viewer', async () => {
    asRole('Viewer');
    show('/agents/a');
    await soul();
    expect(screen.queryByRole('button', { name: 'Save Changes' })).not.toBeInTheDocument();
  });
});

describe('the soul of a workflow', () => {
  it.each([[{}, true], [{ use_soul: true }, true], [{ use_soul: false }, false]])('with %o is on: %s', async (saved, isOn) => {
    state = saved;
    show('/workflows/w');
    expect(await soul()).toHaveAttribute('aria-checked', String(isOn));
    expect(await soul()).toHaveAccessibleDescription(/all steps of this workflow/);
  });

  it('is saved at once and alone, and the canvas stays as it is', async () => {
    let answer = (_: unknown) => {};
    const put = vi.spyOn(apiClient, 'put').mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    vi.spyOn(apiClient, 'post').mockResolvedValue({ data: { node_count: 2, edge_count: 0 } });
    show('/workflows/w');
    await soul();
    act(() => useFlowStore.getState().addNodeFromApi(step('added') as never));
    await userEvent.click(screen.getByRole('button', { name: 'Compile' }));
    expect(await screen.findByText('Compiled')).toBeInTheDocument();
    const canvas = useFlowStore.getState().nodes;
    const loads = vi.mocked(apiClient.get).mock.calls.length;

    await userEvent.click(await soul());
    expect(put.mock.calls).toEqual([['/workflows/w', { use_soul: false }]]);
    expect(await soul()).toBeDisabled();
    await act(async () => answer({ data: {} }));

    expect(await soul()).toBeEnabled();
    expect(await soul()).not.toBeChecked();
    expect(screen.queryByText('Compiled')).not.toBeInTheDocument();
    expect(useFlowStore.getState().nodes).toBe(canvas);
    expect(vi.mocked(apiClient.get).mock.calls).toHaveLength(loads);
  });

  it('goes back and tells when it cannot be saved', async () => {
    vi.spyOn(apiClient, 'put').mockRejectedValue(new Error('No connection'));
    show('/workflows/w');
    await userEvent.click(await soul());
    await waitFor(() => expect(useUIStore.getState().toasts).toMatchObject([{ message: 'No connection', type: 'error' }]));
    expect(await soul()).toBeChecked();
    expect(await soul()).toBeEnabled();
  });

  it('is not offered to a viewer', async () => {
    asRole('Viewer');
    show('/workflows/w');
    expect(await screen.findByRole('button', { name: 'Compile' })).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: 'Use Soul' })).not.toBeInTheDocument();
  });

  it('is not a setting of a step', async () => {
    show('/workflows/w/nodes/n');
    expect(await screen.findByDisplayValue('Step n')).toBeInTheDocument();
    expect(screen.queryByRole('switch', { name: 'Use Soul' })).not.toBeInTheDocument();
  });
});
