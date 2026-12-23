import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import SimulatorPage from '../pages/SimulatorPage';
import * as api from '../api/simulator';
import { getAgent } from '../api/agents';
import { listLLMConfigs } from '../api/llm';
import { getWorkflow } from '../api/workflows';
import { useSimulatorV2Store } from '../stores/simulatorV2Store';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/simulator');
vi.mock('../api/workflows', () => ({ listWorkflows: vi.fn().mockResolvedValue([]), getWorkflow: vi.fn() }));
vi.mock('../api/agents', () => ({ listAgents: vi.fn().mockResolvedValue({ agents: [], total: 0 }), getAgent: vi.fn() }));
vi.mock('../api/llm', () => ({ listLLMConfigs: vi.fn() }));

const SCENARIO = { input_message: 'Hi', expected_output: 'Hello', tags: [] };
const CONFIGS = [
  { id: 'chat', vendor_name: 'openai', name: 'gpt', type: 'read_only' },
  { id: 'image', vendor_name: 'openrouter', name: 'maker/image', type: 'image_generation' },
  { id: 'video', vendor_name: 'openrouter', name: 'maker/video', type: 'video' },
];
const addToast = vi.fn();

async function run(...events: object[]) {
  vi.mocked(api.startSuiteRun).mockImplementation(async (_id, onEvent) => events.forEach((e) => onEvent(e as never)));
  const user = userEvent.setup();
  render(<SimulatorPage />);
  await user.click(screen.getByRole('button', { name: 'Run' }));
  await user.click(screen.getByRole('button', { name: 'Run Test Suite' }));
  await vi.waitFor(() => expect(addToast).toHaveBeenCalled());
}

beforeEach(() => {
  asRole('Builder');
  vi.clearAllMocks();
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.mocked(api.listSuites).mockResolvedValue([]);
  vi.mocked(api.listRuns).mockResolvedValue([]);
  vi.mocked(getWorkflow).mockResolvedValue({ nodes: [] } as never);
  vi.mocked(listLLMConfigs).mockResolvedValue(CONFIGS as never);
  useUIStore.setState({ addToast });
  useSimulatorV2Store.setState({
    entityType: 'workflow', entityId: 'w1', running: false, error: null,
    currentSuite: { id: 's', name: 'S', scenarios: [SCENARIO], evaluators: [] } as never,
  });
});

describe('a run of a test suite', () => {
  it('that ended is called complete', async () => {
    await run({ type: 'run_started', total: 1 }, { type: 'done', total: 1, passed: 1 });
    expect(addToast.mock.calls).toEqual([['Run complete', 'success']]);
  });

  it.each([
    ['failed', [{ type: 'error', message: 'No model.' }], 'No model.'],
    ['ended without a last event', [{ type: 'run_started', total: 1 }], expect.stringContaining('The connection ended before')],
  ])('that %s is not', async (_how, events, reason) => {
    await run(...events);
    expect(addToast.mock.calls).toEqual([[reason, 'error']]);
    expect(screen.getByRole('button', { name: 'Run Test Suite' })).toBeEnabled();
  });
});

describe('the note that tests make real images and videos', () => {
  const NOTE = 'Tests make real images and videos, and each one is charged.';
  const step = (llm_config?: object) => ({ config: { llm_config } });
  const openRun = async () => {
    render(<SimulatorPage />);
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
  };

  it.each([
    ['an image model', { config_id: 'image' }],
    ['a video model', { config_id: 'video' }],
    ['a video model without a saved configuration', { llm: { vendor_name: 'openrouter', name: 'maker/video' } }],
  ])('stands at the button for a workflow with %s in one step', async (_what, llm) => {
    vi.mocked(getWorkflow).mockResolvedValue({ nodes: [step(), step({ config_id: 'chat' }), step(llm)] } as never);
    await openRun();
    expect(await screen.findByText(NOTE)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Run Test Suite' })).toHaveAccessibleDescription(NOTE);
    expect(getWorkflow).toHaveBeenCalledWith('w1');
  });

  it('stands there for such an agent, and goes when another one is chosen', async () => {
    vi.mocked(getAgent).mockImplementation(async (id) => step({ config_id: id === 'a1' ? 'video' : 'chat' }) as never);
    useSimulatorV2Store.setState({ entityType: 'agent', entityId: 'a1' });
    await openRun();
    expect(await screen.findByText(NOTE)).toBeInTheDocument();
    act(() => useSimulatorV2Store.setState({ entityId: 'a2' }));
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
    await vi.waitFor(() => expect(getAgent).toHaveBeenCalledWith('a2'));
    await act(async () => {});
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });

  it('is not there when every model chats', async () => {
    vi.mocked(getWorkflow).mockResolvedValue({ nodes: [step(), step({ config_id: 'chat' })] } as never);
    await openRun();
    await act(async () => {});
    expect(listLLMConfigs).toHaveBeenCalled();
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });

  it('is there when the models cannot be looked up', async () => {
    vi.mocked(getWorkflow).mockRejectedValue(new Error('offline'));
    await openRun();
    expect(await screen.findByText(NOTE)).toBeInTheDocument();
  });
});
