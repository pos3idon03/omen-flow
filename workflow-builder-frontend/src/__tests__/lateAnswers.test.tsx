import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import WorkflowEditorPage from '../pages/WorkflowEditorPage';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import AgentEditorPage from '../pages/AgentEditorPage';
import JobPositionEditorPage from '../pages/JobPositionEditorPage';
import RAGDetailPage from '../pages/RAGDetailPage';
import { getAgent } from '../api/agents';
import { getJobPosition } from '../api/jobPositions';
import { getRAGStore } from '../api/rag';
import { getWorkflow } from '../api/workflows';
import { useRAGStore } from '../stores/ragStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { asRole } from './asRole';

vi.mock('../api/workflows', () => ({ getWorkflow: vi.fn(), listWorkflows: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/rag', async (original) => ({ ...await original<object>(), getRAGStore: vi.fn() }));
vi.mock('../api/agents', async (original) => ({
  ...await original<object>(), getAgent: vi.fn(), listAgents: vi.fn().mockResolvedValue({ agents: [], total: 0 }),
}));
vi.mock('../api/jobPositions', async (original) => ({ ...await original<object>(), getJobPosition: vi.fn() }));
vi.mock('../api/departments', async (original) => ({
  ...await original<object>(), listDepartments: vi.fn().mockResolvedValue([]),
}));
vi.mock('../components/editor/FlowCanvas', () => ({ default: () => null }));
vi.mock('../components/editor/NodeConfigPanel', () => ({ default: () => null }));
vi.mock('../components/rag/DataIngestionTab', () => ({ default: () => null }));

const workflow = (id: string, nodeId = `n-${id}`) => ({
  id, name: `Workflow ${id}`, description: '', created_at: '2026-01-01T00:00:00Z', updated_at: null, edges: [],
  nodes: [{ id: nodeId, workflow_id: id, node_type: 'agent', name: `Node ${id}`, description: '', config: {}, department_id: null }],
  state_config: null, memory_config: null,
});
const ragStore = (id: string) => ({ id, name: `Workflow ${id}`, description: '', mode: 'vector', status: 'ready', config: {} });

/** Answers each request when the test says so. */
function answers<T>(request: (id: string) => Promise<T>) {
  const open = new Map<string, { give: (value: unknown) => Promise<void>; refuse: () => Promise<void> }>();
  vi.mocked(request).mockImplementation((id) => new Promise((resolve, reject) => {
    open.set(id, {
      give: (value) => act(async () => resolve(value as T)),
      refuse: () => act(async () => reject(new Error('Not for you'))),
    });
  }));
  return (id: string) => open.get(id)!;
}

function show(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Link to="/workflows/b">To workflow b</Link>
      <Link to="/rag/b">To base b</Link>
      <Link to="/elsewhere">Leave</Link>
      <Routes>
        <Route path="/workflows/:id" element={<WorkflowEditorPage />} />
        <Route path="/workflows/:workflowId/nodes/:nodeId" element={<WorkflowNodeEditorPage />} />
        <Route path="/rag/:id" element={<RAGDetailPage />} />
        <Route path="/agents/:id" element={<AgentEditorPage />} />
        <Route path="/job-positions/:id" element={<JobPositionEditorPage />} />
        <Route path="/elsewhere" element={<p>Another page</p>} />
        <Route path="*" element={<p>A list</p>} />
      </Routes>
    </MemoryRouter>,
  );
  return userEvent.setup();
}

describe('an answer that comes late', () => {
  beforeEach(() => {
    vi.mocked(getWorkflow).mockClear();
    asRole('workflow_creator');
    useWorkflowStore.setState({ currentWorkflow: null, loading: false, error: null });
    useRAGStore.setState({ currentStore: null, loading: false, error: null });
  });

  describe.each([
    ['workflow', '/workflows', 'To workflow b', getWorkflow, workflow],
    ['knowledge base', '/rag', 'To base b', getRAGStore, ragStore],
  ] as [string, string, string, (id: string) => Promise<unknown>, (id: string) => object][])('for a %s', (_what, path, link, request, made) => {
    it('never shows the one that was open before under the address of the next', async () => {
      const answer = answers(request);
      const user = show(`${path}/a`);
      await answer('a').give(made('a'));
      expect(screen.getByRole('heading', { name: 'Workflow a' })).toBeInTheDocument();
      await user.click(screen.getByText(link));
      expect(screen.queryByText('Workflow a')).not.toBeInTheDocument();
      await answer('b').refuse();
      expect(screen.queryByText('Workflow a')).not.toBeInTheDocument();
      expect(screen.getByText('Not for you')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: 'Execute' })).not.toBeInTheDocument();
    });

    it('does not replace the one that was opened after it', async () => {
      const answer = answers(request);
      const user = show(`${path}/a`);
      await user.click(screen.getByText(link));
      await answer('b').give(made('b'));
      await answer('a').give(made('a'));
      expect(screen.getByRole('heading', { name: 'Workflow b' })).toBeInTheDocument();
      expect(screen.queryByText('Workflow a')).not.toBeInTheDocument();
    });
  });

  it('opens the node of a workflow also when another workflow was open before', async () => {
    useWorkflowStore.setState({ currentWorkflow: workflow('a') as never });
    const answer = answers(getWorkflow);
    show('/workflows/b/nodes/n-b');
    await answer('b').give(workflow('b'));
    expect(screen.getByDisplayValue('Node b')).toBeInTheDocument();
    expect(getWorkflow).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['agent', '/agents/a', getAgent], ['job position', '/job-positions/a', getJobPosition],
  ] as [string, string, (id: string) => Promise<unknown>][])('that refuses an %s takes nobody away from the page that is open now', async (_what, path, request) => {
    const answer = answers(request);
    const user = show(path);
    await user.click(screen.getByText('Leave'));
    expect(screen.getByText('Another page')).toBeInTheDocument();
    const before = document.body.innerHTML;
    await answer('a').refuse();
    expect(document.body.innerHTML).toBe(before);
  });
});
