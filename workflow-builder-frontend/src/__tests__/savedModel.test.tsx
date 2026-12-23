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
import { IMAGE_INFO, VIDEO_INFO_NO_SOUND } from './modelInfo';

const SAVED = { id: 'c', vendor_name: 'ollama', name: 'qwen3', base_url: 'http://new:11434', type: 'read_only', status: 'production', max_tokens: 1, temperature: 0 };
/** The copy in the agent is from before the saved configuration was changed. */
const OLD = { llm: { vendor_name: 'openai', name: 'gpt-old' }, base_url: 'http://old:1', max_tokens: 4096, temperature: 0.5, config_id: 'c' };
const nothing = () => {};

let configs: () => Promise<unknown>;
let modelInfo: () => Promise<unknown>;

beforeEach(() => {
  asRole('Builder');
  configs = () => Promise.resolve({ data: [SAVED] });
  modelInfo = () => Promise.reject(new Error('offline'));
  vi.restoreAllMocks();
  vi.spyOn(apiClient, 'get').mockImplementation((url) => (url.includes('model-info') ? modelInfo() : url === '/llm/vendors' ? Promise.resolve({ data: [] }) : url.includes('llm') ? configs() : Promise.reject(new Error('offline'))));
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

  it('shows the options of an image model in place of tokens and temperature', async () => {
    configs = () => Promise.resolve({ data: [{ ...SAVED, type: 'image_generation' }] });
    await show({ ...OLD, media_options: { resolution: '2K', aspect_ratio: '16:9' } });
    expect(await screen.findByText('Resolution: 2K')).toBeInTheDocument();
    expect(screen.getByText('Aspect ratio: 16:9')).toBeInTheDocument();
    expect(screen.queryByText(/Temperature|Max Tokens/)).not.toBeInTheDocument();
  });

  it('shows the defaults of an image model beside what was chosen, and the price', async () => {
    configs = () => Promise.resolve({ data: [{ ...SAVED, type: 'image_generation' }] });
    modelInfo = () => Promise.resolve({ data: IMAGE_INFO });
    await show({ ...OLD, media_options: { resolution: '2K' } });
    expect(await screen.findByText('Quality: low', {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByText('Resolution: 2K')).toBeInTheDocument();
    expect(screen.getByText('About $0.0225 per image')).toBeInTheDocument();
  });

  it('does not show a saved sound that the video model does not offer, and still shows the price', async () => {
    configs = () => Promise.resolve({ data: [{ ...SAVED, type: 'video' }] });
    modelInfo = () => Promise.resolve({ data: VIDEO_INFO_NO_SOUND });
    await show({ ...OLD, media_options: { generate_audio: true } });
    expect(await screen.findByText('About $0.50 per video', {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByText('Length in seconds: 5')).toBeInTheDocument();
    expect(screen.queryByText(/Sound/)).not.toBeInTheDocument();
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
