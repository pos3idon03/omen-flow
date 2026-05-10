import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useAgentStore } from '../stores/agentStore';
import * as agentApi from '../api/agents';
import type { StandaloneAgent } from '../types/agent';
import type { ExecutionMode } from '../types/node';

vi.mock('../api/agents');

const MOCK_AGENT: StandaloneAgent = {
  id: 'a1',
  name: 'Test Bot',
  description: 'A test agent',
  config: {
    llm_config: { llm: { vendor_name: 'openai', name: 'gpt-4o' }, temperature: 0, max_tokens: 4096 },
    execution_mode: 'solo' as ExecutionMode,
  },
  department_id: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: null,
};

describe('agentStore', () => {
  beforeEach(() => {
    useAgentStore.setState({
      agents: [],
      loading: false,
      error: null,
    });
    vi.clearAllMocks();
  });

  it('fetchAgents loads agents list', async () => {
    vi.mocked(agentApi.listAgents).mockResolvedValue({
      agents: [MOCK_AGENT],
      total: 1,
    });

    await useAgentStore.getState().fetchAgents();

    const state = useAgentStore.getState();
    expect(state.agents).toHaveLength(1);
    expect(state.agents[0].name).toBe('Test Bot');
    expect(state.loading).toBe(false);
    expect(state.error).toBeNull();
  });

  it('fetchAgents handles errors', async () => {
    vi.mocked(agentApi.listAgents).mockRejectedValue(new Error('Network error'));

    await useAgentStore.getState().fetchAgents();

    const state = useAgentStore.getState();
    expect(state.error).toBe('Network error');
    expect(state.loading).toBe(false);
  });

  it('createAgent adds to list', async () => {
    vi.mocked(agentApi.createAgent).mockResolvedValue(MOCK_AGENT);

    const result = await useAgentStore.getState().createAgent({
      name: 'Test Bot',
      description: 'A test agent',
      config: {},
    });

    expect(result.id).toBe('a1');
    expect(useAgentStore.getState().agents).toHaveLength(1);
  });

  it('createAgent prepends to list', async () => {
    useAgentStore.setState({ agents: [MOCK_AGENT] });
    const newAgent = { ...MOCK_AGENT, id: 'a2', name: 'New Bot' };
    vi.mocked(agentApi.createAgent).mockResolvedValue(newAgent);

    await useAgentStore.getState().createAgent({ name: 'New Bot', description: '', config: {} });

    const agents = useAgentStore.getState().agents;
    expect(agents).toHaveLength(2);
    expect(agents[0].id).toBe('a2');
    expect(agents[1].id).toBe('a1');
  });

  it('updateAgent updates in list', async () => {
    useAgentStore.setState({ agents: [MOCK_AGENT] });
    const updated = { ...MOCK_AGENT, name: 'Updated Bot' };
    vi.mocked(agentApi.updateAgent).mockResolvedValue(updated);

    await useAgentStore.getState().updateAgent('a1', { name: 'Updated Bot' });

    expect(useAgentStore.getState().agents[0].name).toBe('Updated Bot');
  });

  it('deleteAgent removes from list', async () => {
    useAgentStore.setState({ agents: [MOCK_AGENT] });
    vi.mocked(agentApi.deleteAgent).mockResolvedValue(undefined);

    await useAgentStore.getState().deleteAgent('a1');

    expect(useAgentStore.getState().agents).toHaveLength(0);
  });
});
