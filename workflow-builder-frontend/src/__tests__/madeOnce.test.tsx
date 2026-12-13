import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import PromptsPage from '../pages/PromptsPage';
import SimulatorPage from '../pages/SimulatorPage';
import * as simulator from '../api/simulator';
import { useAgentStore } from '../stores/agentStore';
import { usePromptStore } from '../stores/promptStore';
import { useSimulatorV2Store } from '../stores/simulatorV2Store';
import { useUIStore } from '../stores/uiStore';
import { asRole } from './asRole';

vi.mock('../api/simulator');
vi.mock('../api/prompts');
vi.mock('../api/workflows', () => ({ listWorkflows: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/agents', () => ({ listAgents: vi.fn().mockResolvedValue({ agents: [], total: 0 }) }));
vi.mock('../utils/nodeDefaults', () => ({ getDefaultConfig: () => ({}) }));

/** The server has the request and has not answered: the time in which a second press makes a second one. */
const noAnswerYet = () => new Promise<never>(() => {});
const inPage = (page: JSX.Element) => render(<MemoryRouter>{page}</MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  useUIStore.setState({ toasts: [], addToast: vi.fn() });
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
});

describe('what is made once, however fast it is asked twice', () => {
  it('a new test suite, with Enter twice', async () => {
    vi.mocked(simulator.listSuites).mockResolvedValue([]);
    vi.mocked(simulator.listRuns).mockResolvedValue([]);
    vi.mocked(simulator.createSuite).mockImplementation(noAnswerYet);
    useSimulatorV2Store.setState({ entityType: 'workflow', entityId: 'w1', currentSuite: null });
    inPage(<SimulatorPage />);
    const name = screen.getByPlaceholderText('New suite name');
    await userEvent.type(name, 'Smoke{Enter}{Enter}');
    expect(simulator.createSuite).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: /Create/ })).toBeDisabled();
  });

  it('a new test suite, with a double click on Create', async () => {
    vi.mocked(simulator.listSuites).mockResolvedValue([]);
    vi.mocked(simulator.listRuns).mockResolvedValue([]);
    vi.mocked(simulator.createSuite).mockImplementation(noAnswerYet);
    useSimulatorV2Store.setState({ entityType: 'workflow', entityId: 'w1', currentSuite: null });
    inPage(<SimulatorPage />);
    await userEvent.type(screen.getByPlaceholderText('New suite name'), 'Smoke');
    await userEvent.dblClick(screen.getByRole('button', { name: /Create/ }));
    expect(simulator.createSuite).toHaveBeenCalledTimes(1);
  });

  it('a copy of an agent, with a double click on Duplicate', async () => {
    const createAgent = vi.fn(noAnswerYet);
    useAgentStore.setState({
      agents: [{ id: 'a1', name: 'Sales Bot', description: '', config: {}, department_id: null, created_at: '2026-01-15T10:00:00Z', updated_at: null } as never],
      loading: false, error: null, fetchAgents: vi.fn(), createAgent,
    });
    inPage(<AgentsPage />);
    await userEvent.dblClick(screen.getByRole('button', { name: 'Duplicate agent' }));
    expect(createAgent).toHaveBeenCalledTimes(1);
  });

  it('a copy of a prompt, with a double click on Duplicate', async () => {
    const createPrompt = vi.fn(noAnswerYet);
    usePromptStore.setState({
      prompts: [{ id: 'p1', name: 'Billing', role: 'r', task: 't', constraints: '', structure: '', examples: '', created_at: '2026-01-15T10:00:00Z', updated_at: null }],
      loading: false, error: null, fetchPrompts: vi.fn(), createPrompt,
    });
    inPage(<PromptsPage />);
    await userEvent.dblClick(screen.getByRole('button', { name: 'Duplicate prompt' }));
    expect(createPrompt).toHaveBeenCalledTimes(1);
  });

  it('a second copy can be made once the first has come', async () => {
    const createPrompt = vi.fn().mockResolvedValue({});
    usePromptStore.setState({
      prompts: [{ id: 'p1', name: 'Billing', role: 'r', task: 't', constraints: '', structure: '', examples: '', created_at: '2026-01-15T10:00:00Z', updated_at: null }],
      loading: false, error: null, fetchPrompts: vi.fn(), createPrompt,
    });
    inPage(<PromptsPage />);
    const duplicate = screen.getByRole('button', { name: 'Duplicate prompt' });
    await userEvent.click(duplicate);
    await vi.waitFor(() => expect(duplicate).toBeEnabled());
    await userEvent.click(duplicate);
    expect(createPrompt).toHaveBeenCalledTimes(2);
  });
});
