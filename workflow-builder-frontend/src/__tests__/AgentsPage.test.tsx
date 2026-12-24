import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import { useAgentStore } from '../stores/agentStore';
import { useUIStore } from '../stores/uiStore';

vi.mock('../api/agents');
vi.mock('../utils/nodeDefaults', () => ({
  getDefaultConfig: () => ({ llm_config: {}, execution_mode: 'solo' }),
}));

import type { StandaloneAgent } from '../types/agent';
import type { ExecutionMode } from '../types/node';
import { asRole } from './asRole';

const MOCK_AGENT: StandaloneAgent = {
  id: 'a1',
  name: 'Sales Bot',
  description: 'Handles sales queries',
  config: {
    llm_config: { llm: { vendor_name: 'openai', name: 'gpt-4' }, temperature: 0, max_tokens: 4096 },
    execution_mode: 'solo' as ExecutionMode,
  },
  department_id: null,
  created_at: '2026-01-15T10:00:00Z',
  updated_at: null,
};

describe('AgentsPage', () => {
  beforeEach(() => {
    asRole('Builder');
    useAgentStore.setState({
      agents: [],
      loading: false,
      error: null,
      fetchAgents: vi.fn(),
      createAgent: vi.fn(),
      updateAgent: vi.fn(),
      deleteAgent: vi.fn(),
    });
    useUIStore.setState({ toasts: [], addToast: vi.fn() });
    vi.clearAllMocks();
  });

  it('renders Create Agent button', () => {
    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    expect(screen.getAllByText('Create Agent').length).toBeGreaterThan(0);
  });

  it('offers to plan with AI in the create modal', () => {
    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getAllByText('Create Agent')[0]);
    // The page has a button of this name as well.
    expect(within(screen.getByRole('dialog')).getByRole('button', { name: 'Plan with AI' })).toBeInTheDocument();
    expect(screen.getByLabelText('Planner Input')).toHaveAttribute('placeholder', expect.stringContaining('Plan with AI'));
  });

  it('shows empty state when no agents', () => {
    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    expect(screen.getByText(/No agents yet/)).toBeInTheDocument();
  });

  it('renders agent list', () => {
    useAgentStore.setState({ agents: [MOCK_AGENT] });

    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    expect(screen.getByText('Sales Bot')).toBeInTheDocument();
    expect(screen.getByText('Handles sales queries')).toBeInTheDocument();
    expect(screen.getByText('gpt-4')).toBeInTheDocument();
    expect(screen.getByText('solo')).toBeInTheDocument();
  });

  it('shows loading spinner when loading', () => {
    useAgentStore.setState({ loading: true });

    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    expect(document.querySelector('.animate-spin')).toBeInTheDocument();
  });

  it('shows error message', () => {
    useAgentStore.setState({ error: 'Failed to load agents' });

    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    expect(screen.getByText('Failed to load agents')).toBeInTheDocument();
  });

  it('renders search input', () => {
    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    expect(screen.getByPlaceholderText('Search agents...')).toBeInTheDocument();
  });

  it('duplicates an agent with "-copy" suffix', async () => {
    const createAgent = vi.fn().mockResolvedValue({ ...MOCK_AGENT, id: 'a2', name: 'Sales Bot-copy' });
    const addToast = vi.fn();
    useAgentStore.setState({ agents: [MOCK_AGENT], createAgent });
    useUIStore.setState({ addToast });

    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    const duplicateBtn = screen.getByTitle('Duplicate agent');
    fireEvent.click(duplicateBtn);

    await vi.waitFor(() => {
      expect(createAgent).toHaveBeenCalledWith({
        name: 'Sales Bot-copy',
        description: MOCK_AGENT.description,
        config: MOCK_AGENT.config,
        department_id: MOCK_AGENT.department_id,
      });
      expect(addToast).toHaveBeenCalledWith('Agent duplicated', 'success');
    });
  });

  it('shows error toast when duplicate fails', async () => {
    const createAgent = vi.fn().mockRejectedValue(new Error('Duplicate failed'));
    const addToast = vi.fn();
    useAgentStore.setState({ agents: [MOCK_AGENT], createAgent });
    useUIStore.setState({ addToast });

    render(
      <MemoryRouter>
        <AgentsPage />
      </MemoryRouter>,
    );

    const duplicateBtn = screen.getByTitle('Duplicate agent');
    fireEvent.click(duplicateBtn);

    await vi.waitFor(() => {
      expect(addToast).toHaveBeenCalledWith('Duplicate failed', 'error');
    });
  });
});
