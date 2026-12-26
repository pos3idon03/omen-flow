import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { findSimilarAgents } from '../api/agents';
import AgentSelectorModal from '../components/modals/AgentSelectorModal';
import AgentPlannerPage from '../pages/AgentPlannerPage';
import AgentsPage from '../pages/AgentsPage';
import { useAgentStore } from '../stores/agentStore';
import type { SimilarAgent } from '../types/agent';
import { asRole } from './asRole';

vi.mock('../api/client');
vi.mock('../api/agents');
vi.mock('../components/agents/AgentPlannerSidebar', () => ({ default: () => null }));
vi.mock('../components/agents/AgentPlannerChatPanel', () => ({
  default: ({ onBegin }: { onBegin: (text: string) => void }) => <button onClick={() => onBegin('Check invoices')}>Send to planner</button>,
}));

const FOUND: SimilarAgent = { id: 'a', name: 'Invoice checker', description: 'Checks', reason: 'It compares invoices with orders.' };
const createAgent = vi.fn();
const button = (name: string) => screen.getByRole('button', { name });
const Where = () => <p>{useLocation().pathname}</p>;

beforeEach(() => {
  vi.resetAllMocks();
  asRole('Builder');
  createAgent.mockResolvedValue({ id: 'new' });
  useAgentStore.setState({
    agents: [{ id: 'a', name: 'Invoice checker', description: '', config: {} }] as never, loading: false, error: null, fetchAgents: vi.fn(), createAgent,
  });
  vi.mocked(findSimilarAgents).mockResolvedValue([FOUND]);
});

describe('creating an agent', () => {
  const open = async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={['/agents']}>
        <Where />
        <Routes><Route path="/agents" element={<AgentsPage />} /><Route path="*" element={null} /></Routes>
      </MemoryRouter>,
    );
    await user.click(button('Create Agent'));
    await user.type(screen.getByLabelText('Name'), 'Invoices');
    return user;
  };

  it('shows first what exists, and goes on when the person wants to', async () => {
    const user = await open();
    await user.click(button('Create'));
    expect(await screen.findByText('It compares invoices with orders.')).toBeInTheDocument();
    expect(createAgent).not.toHaveBeenCalled();
    await user.click(button('Create anyway'));
    await waitFor(() => expect(createAgent).toHaveBeenCalledTimes(1));
    expect(findSimilarAgents).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['nothing is found', () => vi.mocked(findSimilarAgents).mockResolvedValue([])],
    ['the look fails', () => vi.mocked(findSimilarAgents).mockRejectedValue(new Error('offline'))],
  ])('needs one press when %s', async (_when, prepare) => {
    prepare();
    const user = await open();
    await user.click(button('Create'));
    await waitFor(() => expect(createAgent).toHaveBeenCalledTimes(1));
    expect(await screen.findByText('/agents/new')).toBeInTheDocument();
  });

  it('creates nothing after the window was closed', async () => {
    let answer: (found: SimilarAgent[]) => void = () => {};
    vi.mocked(findSimilarAgents).mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    const user = await open();
    await user.click(button('Create'));
    await user.click(button('Cancel'));
    await act(async () => answer([]));
    expect(createAgent).not.toHaveBeenCalled();
  });

  it('looks before planning too', async () => {
    const user = await open();
    await user.click(screen.getAllByRole('button', { name: 'Plan with AI' }).pop()!);
    await user.click(await screen.findByRole('button', { name: 'Plan anyway' }));
    expect(await screen.findByText('/agents/planner')).toBeInTheDocument();
  });
});

describe('the planner', () => {
  const show = (state: object) => render(
    <MemoryRouter initialEntries={[{ pathname: '/agents/planner', state }]}><AgentPlannerPage /></MemoryRouter>,
  );

  it('names them beside its work', async () => {
    show({});
    await userEvent.click(button('Send to planner'));
    expect(await screen.findByText('Invoice checker')).toBeInTheDocument();
  });

  it('does not repeat what the person has just seen', async () => {
    show({ initialIntent: 'Check invoices', hasLooked: true });
    await userEvent.click(button('Send to planner'));
    expect(findSimilarAgents).not.toHaveBeenCalled();
  });
});

it('a step of a workflow gets an agent that was found', async () => {
  const user = userEvent.setup();
  const select = vi.fn();
  render(<MemoryRouter><AgentSelectorModal open onClose={vi.fn()} onSelectExisting={select} onCreateNew={vi.fn()} /></MemoryRouter>);
  await user.type(screen.getByLabelText('What should this step do?'), 'Check invoices{Enter}');
  await user.click(await screen.findByRole('button', { name: 'Use this agent' }));
  await user.click(button('Add Node'));
  expect(select.mock.calls[0][0].id).toBe('a');

  vi.mocked(findSimilarAgents).mockResolvedValue([]);
  await user.type(screen.getByLabelText('What should this step do?'), ' and paint{Enter}');
  expect(await screen.findByText(/No agent was found/)).toBeInTheDocument();
});
