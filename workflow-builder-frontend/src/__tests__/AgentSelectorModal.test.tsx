import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AgentSelectorModal from '../components/modals/AgentSelectorModal';
import { useAgentStore } from '../stores/agentStore';
import type { StandaloneAgent } from '../types/agent';
import type { ExecutionMode } from '../types/node';

vi.mock('../api/agents');

const MOCK_AGENTS: StandaloneAgent[] = [
  {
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
  },
  {
    id: 'a2',
    name: 'Support Agent',
    description: 'Customer support',
    config: {
      llm_config: { llm: { vendor_name: 'openai', name: 'gpt-4o' }, temperature: 0.5, max_tokens: 2048 },
      execution_mode: 'solo' as ExecutionMode,
    },
    department_id: null,
    created_at: '2026-02-01T10:00:00Z',
    updated_at: null,
  },
];

const mockOnSelectExisting = vi.fn();
const mockOnCreateNew = vi.fn();
const mockOnClose = vi.fn();

function renderModal(open = true) {
  return render(
    <AgentSelectorModal
      open={open}
      onClose={mockOnClose}
      onSelectExisting={mockOnSelectExisting}
      onCreateNew={mockOnCreateNew}
    />,
  );
}

describe('AgentSelectorModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAgentStore.setState({
      agents: MOCK_AGENTS,
      loading: false,
      error: null,
      fetchAgents: vi.fn(),
      createAgent: vi.fn(),
      updateAgent: vi.fn(),
      deleteAgent: vi.fn(),
    });
  });

  it('does not render when closed', () => {
    renderModal(false);
    expect(screen.queryByText('Add Agent Node')).not.toBeInTheDocument();
  });

  it('renders modal title and description when open', () => {
    renderModal();
    expect(screen.getByText('Add Agent Node')).toBeInTheDocument();
    expect(screen.getByText(/Choose an existing agent/)).toBeInTheDocument();
  });

  it('renders dropdown with available agents', () => {
    renderModal();
    expect(screen.getByText('-- Select an Agent --')).toBeInTheDocument();
    const options = screen.getAllByRole('option');
    expect(options).toHaveLength(3);
    expect(options[0]).toHaveTextContent('-- Select an Agent --');
    expect(options[1]).toHaveTextContent('Sales Bot');
    expect(options[2]).toHaveTextContent('Support Agent');
  });

  it('disables Add Node button when no agent is selected', () => {
    renderModal();
    const addBtn = screen.getByRole('button', { name: 'Add Node' });
    expect(addBtn).toBeDisabled();
  });

  it('enables Add Node button after selecting an agent', async () => {
    const user = userEvent.setup();
    renderModal();

    const select = screen.getByRole('combobox');
    await user.selectOptions(select, 'a1');

    const addBtn = screen.getByRole('button', { name: 'Add Node' });
    expect(addBtn).not.toBeDisabled();
  });

  it('calls onSelectExisting with the chosen agent on Add Node click', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.selectOptions(screen.getByRole('combobox'), 'a1');
    await user.click(screen.getByRole('button', { name: 'Add Node' }));

    expect(mockOnSelectExisting).toHaveBeenCalledTimes(1);
    expect(mockOnSelectExisting).toHaveBeenCalledWith(MOCK_AGENTS[0], true);
  });

  it('calls onCreateNew when Create New is clicked', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole('button', { name: /Create New/ }));

    expect(mockOnCreateNew).toHaveBeenCalledTimes(1);
  });

  it('calls onClose when Cancel is clicked', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(mockOnClose).toHaveBeenCalledTimes(1);
  });

  it('shows description preview when an agent is selected', async () => {
    const user = userEvent.setup();
    renderModal();

    expect(screen.queryByText('Handles sales queries')).not.toBeInTheDocument();

    await user.selectOptions(screen.getByRole('combobox'), 'a1');

    expect(screen.getByText('Handles sales queries')).toBeInTheDocument();
  });

  it('shows loading spinner while agents are being fetched', () => {
    useAgentStore.setState({ loading: true, agents: [] });
    renderModal();

    expect(document.querySelector('.animate-spin')).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  });

  it('fetches agents when modal opens', () => {
    const fetchAgents = vi.fn();
    useAgentStore.setState({ fetchAgents });

    renderModal();

    expect(fetchAgents).toHaveBeenCalledTimes(1);
  });
});
