import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import NodeConfigPanel from '../components/editor/NodeConfigPanel';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import apiClient from '../api/client';
import { useAgentStore } from '../stores/agentStore';
import { useFlowStore } from '../stores/flowStore';
import { useLLMStore } from '../stores/llmStore';
import { asRole } from './asRole';

const SAVED = { id: 'c', vendor_name: 'ollama', name: 'qwen3', base_url: 'http://new:11434', type: 'read_only', status: 'production', max_tokens: 1, temperature: 0 };
/** The copy in the agent is from before the saved configuration was changed. */
const OLD = { llm: { vendor_name: 'openai', name: 'gpt-old' }, base_url: 'http://old:1', max_tokens: 4096, temperature: 0.5, config_id: 'c' };
const nothing = () => {};

let configs: () => Promise<unknown>;

beforeEach(() => {
  asRole('Builder');
  configs = () => Promise.resolve({ data: [SAVED] });
  vi.restoreAllMocks();
  vi.spyOn(apiClient, 'get').mockImplementation((url) => (url.includes('llm') ? configs() : Promise.reject(new Error('offline'))));
  useLLMStore.setState({ configs: [], loading: false, loaded: false, error: null });
});

const FIELDS = { name: 'x', description: '', onNameChange: nothing, onDescriptionChange: nothing, onConfigChange: nothing, onSave: nothing, saving: false };
const FORMS = {
  agent: (llm_config: object) => <AgentConfigTabs {...FIELDS} config={{ llm_config }} />,
  node: (llm_config: object) => <WorkflowNodeConfigTabs {...FIELDS} mode="edit" nodeType="agent" config={{ llm_config }} />,
};

describe.each(Object.entries(FORMS))('the model in the form of an %s', (_name, form) => {
  const show = async (llm_config: object) => {
    render(<MemoryRouter>{form(llm_config)}</MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: 'LLM' }));
  };

  it('is the one of the saved configuration', async () => {
    await show(OLD);
    expect(await screen.findByText('Model: qwen3')).toBeInTheDocument();
    expect(screen.getByText('Vendor: ollama')).toBeInTheDocument();
    expect(screen.getByText('Address: http://new:11434')).toBeInTheDocument();
    expect(screen.getByText('Temperature: 0.5')).toBeInTheDocument();
    expect(screen.queryByText(/gpt-old|old:1/)).not.toBeInTheDocument();
  });

  it('is missing when the saved configuration was deleted', async () => {
    configs = () => Promise.resolve({ data: [] });
    await show(OLD);
    expect(await screen.findByText(/saved model configuration does not exist any more.*Choose another one/)).toBeInTheDocument();
    expect(screen.queryByText(/gpt-old/)).not.toBeInTheDocument();
  });

  it('can be asked for again when it could not be loaded', async () => {
    configs = () => Promise.reject(new Error('offline'));
    await show(OLD);
    await screen.findByText(/could not be loaded/);
    expect(screen.queryByText(/does not exist any more/)).not.toBeInTheDocument();
    configs = () => Promise.resolve({ data: [SAVED] });
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Model: qwen3')).toBeInTheDocument();
  });

  it('is its own without a saved configuration', async () => {
    await show({ ...OLD, config_id: undefined });
    expect(screen.getByText('Model: gpt-old')).toBeInTheDocument();
    expect(screen.getByText('Address: http://old:1')).toBeInTheDocument();
  });
});

it('is the saved one in the list of agents and beside the canvas', async () => {
  useAgentStore.setState({
    agents: [{ ...FIELDS, id: 'a', name: 'Helper', config: { llm_config: OLD } }] as never, loading: false, fetchAgents: async () => {},
  });
  const { unmount } = render(<MemoryRouter><AgentsPage /></MemoryRouter>);
  expect(await screen.findByText('qwen3')).toBeInTheDocument();
  unmount();
  const apiData = { id: 'n', node_type: 'agent', name: 'Writer', description: '', config: { llm_config: OLD } };
  useFlowStore.setState({ selectedNodeId: 'n', nodes: [{ id: 'n', position: { x: 0, y: 0 }, data: { apiData } }] as never });
  render(<MemoryRouter><NodeConfigPanel onEditNode={vi.fn()} /></MemoryRouter>);
  expect(await screen.findByText('Model: qwen3')).toBeInTheDocument();
});
