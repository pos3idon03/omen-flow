import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import AgentEditorPage from '../pages/AgentEditorPage';
import AgentsPage from '../pages/AgentsPage';
import WorkflowNodeEditorPage from '../pages/WorkflowNodeEditorPage';
import NodeConfigPanel from '../components/editor/NodeConfigPanel';
import apiClient from '../api/client';
import { useAgentStore } from '../stores/agentStore';
import { useFlowStore } from '../stores/flowStore';
import { useLLMStore } from '../stores/llmStore';
import { useWorkflowStore } from '../stores/workflowStore';
import { asRole } from './asRole';

vi.mock('../components/agents/AgentChatPanel', () => ({ default: () => null }));

const CHOSEN = { llm: { vendor_name: 'openai', name: 'gpt-4o' }, max_tokens: 4096, temperature: 0 };
const NO_MODEL = [
  ['no llm_config', undefined],
  ['null', null],
  ['only settings', { max_tokens: 4096, temperature: 0 }],
  ['an empty model', { llm: { vendor_name: '', name: ' ' }, max_tokens: 4096, temperature: 0 }],
] as const;

let saved: Record<string, unknown>;

/** The server has this agent and this node, and no saved model configuration. */
function serverHas(config: Record<string, unknown>) {
  const agent = { id: 'a', name: 'Helper', description: '', config, department_id: null };
  const node = { ...agent, id: 'n', workflow_id: 'w', node_type: 'agent' };
  vi.spyOn(apiClient, 'get').mockImplementation((url) => {
    if (url.endsWith('/agents/a')) return Promise.resolve({ data: agent });
    if (url.endsWith('/workflows/w')) return Promise.resolve({ data: { id: 'w', name: 'Flow', nodes: [node], edges: [] } });
    if (url.includes('llm')) return Promise.resolve({ data: [] });
    return Promise.reject(new Error('offline'));
  });
  vi.spyOn(apiClient, 'put').mockImplementation((_url, body) => {
    saved = JSON.parse(JSON.stringify(body));
    return Promise.resolve({ data: { ...agent, ...(body as object) } });
  });
}

beforeEach(() => {
  asRole('Builder');
  vi.restoreAllMocks();
  saved = {};
  useLLMStore.setState({ configs: [], loading: false, loaded: false, error: null });
  useWorkflowStore.setState({ currentWorkflow: null });
});

const PAGES = {
  agent: ['/agents/a', '/agents/:id', <AgentEditorPage />],
  node: ['/workflows/w/nodes/n', '/workflows/:workflowId/nodes/:nodeId', <WorkflowNodeEditorPage />],
} as const;

describe.each(Object.entries(PAGES))('the page of one %s', (_name, [address, path, page]) => {
  const show = async () => {
    render(<MemoryRouter initialEntries={[address]}><Routes><Route path={path} element={page} /></Routes></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'LLM' }));
  };

  it.each(NO_MODEL)('says that the system default is used with %s', async (_case, llm_config) => {
    serverHas({ llm_config });
    await show();
    expect(screen.getByText('System default model')).toBeInTheDocument();
    expect(screen.getByText(/primary LLM in Settings/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Select' })).toBeInTheDocument();
  });

  it('goes back to the system default, also when no configuration is saved, and saves no model', async () => {
    serverHas({ llm_config: CHOSEN, skills: ['s'] });
    await show();
    expect(screen.getByText('Model: gpt-4o')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Change' }));
    const dialog = within(screen.getByRole('dialog'));
    await userEvent.selectOptions(dialog.getByRole('combobox', { name: 'LLM Configuration' }), 'System default model');
    await userEvent.click(dialog.getByRole('button', { name: 'Use Config' }));
    expect(screen.getByText('System default model')).toBeInTheDocument();
    expect(screen.queryByText('Model: gpt-4o')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Select' })).toHaveFocus();

    await userEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
    await waitFor(() => expect(saved.config).toMatchObject({ skills: ['s'] }));
    expect(saved.config).not.toHaveProperty('llm_config');
  });
});

it.each(NO_MODEL)('the list of agents says "System default" with %s', async (_case, llm_config) => {
  serverHas({});
  useAgentStore.setState({
    agents: [{ id: 'a', name: 'Helper', description: '', config: { llm_config } }] as never, loading: false, fetchAgents: async () => {},
  });
  render(<MemoryRouter><AgentsPage /></MemoryRouter>);
  expect(await screen.findByText('System default')).toBeInTheDocument();
});

describe('beside the canvas', () => {
  const show = (node_type: string, config: object) => {
    const apiData = { id: 'n', node_type, name: 'Writer', description: '', config };
    useFlowStore.setState({ selectedNodeId: 'n', nodes: [{ id: 'n', position: { x: 0, y: 0 }, data: { apiData } }] as never });
    render(<MemoryRouter><NodeConfigPanel onEditNode={vi.fn()} /></MemoryRouter>);
  };

  it.each(['agent', 'supervisor', 'human'])('a new %s uses the system default', (type) => {
    show(type, {});
    expect(screen.getByText('System default model')).toBeInTheDocument();
  });

  it('a node that uses no model says nothing about one', () => {
    show('start', {});
    expect(screen.queryByText('System default model')).not.toBeInTheDocument();
  });
});
