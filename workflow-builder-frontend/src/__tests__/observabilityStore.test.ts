import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useObservabilityStore, daysAgo, today } from '../stores/observabilityStore';
import { useUIStore } from '../stores/uiStore';
import * as observabilityApi from '../api/observability';

vi.mock('../api/observability');

const MOCK_SUMMARY = {
  total_tokens: 5000,
  prompt_tokens_cost: 0.075,
  completion_tokens_cost: 0.05,
  total_cost: 0.125,
  total_runs: 10,
  avg_tokens_per_run: 500,
  top_model: 'gpt-4',
  period_days: 7,
};

const MOCK_TOKEN_USAGE = {
  data: [
    { date: '2026-03-10', prompt_tokens: 300, completion_tokens: 200, total_tokens: 500, prompt_tokens_cost: 0.006, completion_tokens_cost: 0.004, total_cost: 0.01 },
  ],
  granularity: 'day',
};

const MOCK_BY_MODEL = {
  data: [
    { model: 'gpt-4', total_tokens: 3000, prompt_tokens: 1800, completion_tokens: 1200, run_count: 5, prompt_tokens_cost: 0.054, completion_tokens_cost: 0.036, total_cost: 0.09 },
  ],
};

const MOCK_BY_WORKFLOW = {
  data: [
    { workflow_id: 'wf1', workflow_name: 'Email Bot', total_tokens: 2000, run_count: 4, prompt_tokens_cost: 0.03, completion_tokens_cost: 0.02, total_cost: 0.05 },
  ],
};

const MOCK_BY_AGENT = {
  data: [
    { agent_name: 'researcher', node_type: 'agent', total_tokens: 1500, prompt_tokens: 900, completion_tokens: 600, run_count: 3, prompt_tokens_cost: 0.024, completion_tokens_cost: 0.016, total_cost: 0.04 },
  ],
};

const MOCK_OTHER = {
  data: [
    { source_label: 'Routing / Orchestrator', total_tokens: 200, prompt_tokens: 100, completion_tokens: 100, prompt_tokens_cost: 0.01, completion_tokens_cost: 0.01, total_cost: 0.02 },
  ],
};

const MOCK_WORKFLOWS = {
  data: [
    { workflow_id: 'wf1', workflow_name: 'Email Bot', total_runs: 5, total_tokens: 1000, prompt_tokens: 600, completion_tokens: 400, total_cost: 0.1 },
  ],
  total: 1,
};

function mockAllApis() {
  vi.mocked(observabilityApi.fetchUsageSummary).mockResolvedValue(MOCK_SUMMARY);
  vi.mocked(observabilityApi.fetchTokenUsageOverTime).mockResolvedValue(MOCK_TOKEN_USAGE);
  vi.mocked(observabilityApi.fetchUsageByModel).mockResolvedValue(MOCK_BY_MODEL);
  vi.mocked(observabilityApi.fetchUsageByWorkflow).mockResolvedValue(MOCK_BY_WORKFLOW);
  vi.mocked(observabilityApi.fetchUsageByAgent).mockResolvedValue(MOCK_BY_AGENT);
  vi.mocked(observabilityApi.fetchUsageOther).mockResolvedValue(MOCK_OTHER);
  vi.mocked(observabilityApi.fetchWorkflows).mockResolvedValue(MOCK_WORKFLOWS);
  vi.mocked(observabilityApi.fetchAgents).mockResolvedValue({ data: [], total: 0 });
}

function flushMicrotasks() {
  return new Promise<void>((resolve) => setTimeout(resolve, 0));
}

describe('observabilityStore', () => {
  beforeEach(() => {
    useObservabilityStore.setState({
      summary: null,
      tokenUsageOverTime: [],
      granularity: 'day',
      usageByModel: [],
      usageByWorkflow: [],
      usageByAgent: [],
      usageOther: [],
      workflows: [],
      workflowsTotal: 0,
      summaryLoading: false,
      tokenUsageLoading: false,
      usageByModelLoading: false,
      usageByWorkflowLoading: false,
      usageByAgentLoading: false,
      usageOtherLoading: false,
      workflowsLoading: false,
      error: null,
      startDate: '2026-03-01',
      endDate: '2026-03-31',
    });
    vi.clearAllMocks();
  });

  it('fetchAll loads all datasets in parallel', async () => {
    mockAllApis();

    useObservabilityStore.getState().fetchAll('2026-03-01', '2026-03-31');
    await flushMicrotasks();

    const state = useObservabilityStore.getState();
    expect(state.summary).toEqual(MOCK_SUMMARY);
    expect(state.tokenUsageOverTime).toEqual(MOCK_TOKEN_USAGE.data);
    expect(state.usageByModel).toEqual(MOCK_BY_MODEL.data);
    expect(state.usageByWorkflow).toEqual(MOCK_BY_WORKFLOW.data);
    expect(state.usageByAgent).toEqual(MOCK_BY_AGENT.data);
    expect(state.usageOther).toEqual(MOCK_OTHER.data);
    expect(state.workflows).toEqual(MOCK_WORKFLOWS.data);
    expect(state.workflowsTotal).toBe(1);
    expect(state.summaryLoading).toBe(false);
    expect(state.tokenUsageLoading).toBe(false);
    expect(state.usageByModelLoading).toBe(false);
    expect(state.usageByWorkflowLoading).toBe(false);
    expect(state.usageByAgentLoading).toBe(false);
    expect(state.usageOtherLoading).toBe(false);
    expect(state.workflowsLoading).toBe(false);
    expect(state.error).toBeNull();
  });

  it('fetchAll sets all loading flags to true synchronously', () => {
    mockAllApis();

    useObservabilityStore.getState().fetchAll('2026-03-01', '2026-03-31');

    const state = useObservabilityStore.getState();
    expect(state.summaryLoading).toBe(true);
    expect(state.tokenUsageLoading).toBe(true);
    expect(state.usageByModelLoading).toBe(true);
    expect(state.usageByWorkflowLoading).toBe(true);
    expect(state.usageByAgentLoading).toBe(true);
    expect(state.usageOtherLoading).toBe(true);
    expect(state.workflowsLoading).toBe(true);
  });

  it('fetchAll handles a single section error while others succeed', async () => {
    vi.mocked(observabilityApi.fetchUsageSummary).mockRejectedValue(new Error('Network error'));
    vi.mocked(observabilityApi.fetchTokenUsageOverTime).mockResolvedValue(MOCK_TOKEN_USAGE);
    vi.mocked(observabilityApi.fetchUsageByModel).mockResolvedValue(MOCK_BY_MODEL);
    vi.mocked(observabilityApi.fetchUsageByWorkflow).mockResolvedValue(MOCK_BY_WORKFLOW);
    vi.mocked(observabilityApi.fetchUsageByAgent).mockResolvedValue(MOCK_BY_AGENT);
    vi.mocked(observabilityApi.fetchUsageOther).mockResolvedValue(MOCK_OTHER);
    vi.mocked(observabilityApi.fetchWorkflows).mockResolvedValue(MOCK_WORKFLOWS);
    vi.mocked(observabilityApi.fetchAgents).mockResolvedValue({ data: [], total: 0 });

    useObservabilityStore.getState().fetchAll();
    await flushMicrotasks();

    const state = useObservabilityStore.getState();
    expect(state.error).toBe('Network error');
    expect(state.summaryLoading).toBe(false);
    expect(state.summary).toBeNull();
    expect(state.tokenUsageOverTime).toEqual(MOCK_TOKEN_USAGE.data);
    expect(state.tokenUsageLoading).toBe(false);
    expect(state.usageByAgent).toEqual(MOCK_BY_AGENT.data);
    expect(state.workflows).toEqual(MOCK_WORKFLOWS.data);
  });

  it('partial resolution updates state incrementally', async () => {
    let resolveSummary!: (v: typeof MOCK_SUMMARY) => void;
    const summaryPromise = new Promise<typeof MOCK_SUMMARY>((r) => { resolveSummary = r; });
    vi.mocked(observabilityApi.fetchUsageSummary).mockReturnValue(summaryPromise);
    vi.mocked(observabilityApi.fetchTokenUsageOverTime).mockResolvedValue(MOCK_TOKEN_USAGE);
    vi.mocked(observabilityApi.fetchUsageByModel).mockResolvedValue(MOCK_BY_MODEL);
    vi.mocked(observabilityApi.fetchUsageByWorkflow).mockResolvedValue(MOCK_BY_WORKFLOW);
    vi.mocked(observabilityApi.fetchUsageByAgent).mockResolvedValue(MOCK_BY_AGENT);
    vi.mocked(observabilityApi.fetchUsageOther).mockResolvedValue(MOCK_OTHER);
    vi.mocked(observabilityApi.fetchWorkflows).mockResolvedValue(MOCK_WORKFLOWS);
    vi.mocked(observabilityApi.fetchAgents).mockResolvedValue({ data: [], total: 0 });

    useObservabilityStore.getState().fetchAll('2026-03-01', '2026-03-31');
    await flushMicrotasks();

    const mid = useObservabilityStore.getState();
    expect(mid.summaryLoading).toBe(true);
    expect(mid.summary).toBeNull();
    expect(mid.tokenUsageLoading).toBe(false);
    expect(mid.tokenUsageOverTime).toEqual(MOCK_TOKEN_USAGE.data);
    expect(mid.workflowsLoading).toBe(false);
    expect(mid.workflows).toEqual(MOCK_WORKFLOWS.data);

    resolveSummary(MOCK_SUMMARY);
    await flushMicrotasks();

    const final = useObservabilityStore.getState();
    expect(final.summaryLoading).toBe(false);
    expect(final.summary).toEqual(MOCK_SUMMARY);
  });

  it('setDateRange updates dates without triggering fetch', () => {
    useObservabilityStore.getState().setDateRange('2026-04-01', '2026-04-07');

    const state = useObservabilityStore.getState();
    expect(state.startDate).toBe('2026-04-01');
    expect(state.endDate).toBe('2026-04-07');

    expect(observabilityApi.fetchUsageSummary).not.toHaveBeenCalled();
    expect(observabilityApi.fetchTokenUsageOverTime).not.toHaveBeenCalled();
    expect(observabilityApi.fetchUsageByModel).not.toHaveBeenCalled();
    expect(observabilityApi.fetchUsageByWorkflow).not.toHaveBeenCalled();
    expect(observabilityApi.fetchUsageByAgent).not.toHaveBeenCalled();
    expect(observabilityApi.fetchUsageOther).not.toHaveBeenCalled();
    expect(observabilityApi.fetchWorkflows).not.toHaveBeenCalled();
  });

  it('fetchAll uses store dates when no arguments provided', async () => {
    mockAllApis();

    useObservabilityStore.getState().fetchAll();
    await flushMicrotasks();

    expect(observabilityApi.fetchUsageSummary).toHaveBeenCalledWith('2026-03-01', '2026-03-31');
    expect(observabilityApi.fetchTokenUsageOverTime).toHaveBeenCalledWith('2026-03-01', '2026-03-31');
  });
});

describe('forceStopRun', () => {
  beforeEach(() => {
    useObservabilityStore.setState({
      liveRuns: [
        { thread_id: 't-1', workflow_id: 'wf-1', workflow_name: 'Bot A', started_at: null, current_step: '', status: 'interrupted' },
        { thread_id: 't-2', workflow_id: 'wf-2', workflow_name: 'Bot B', started_at: null, current_step: '', status: 'running' },
      ],
      forceStoppingThreadIds: new Set(),
    });
    vi.clearAllMocks();
  });

  it('removes the stopped run from liveRuns on success', async () => {
    vi.mocked(observabilityApi.forceStopRun).mockResolvedValue({
      stopped: true,
      outcome: 'ended',
      thread_id: 't-1',
      in_memory_cancelled: true,
      message: '',
    });

    await useObservabilityStore.getState().forceStopRun('t-1');

    const state = useObservabilityStore.getState();
    expect(state.liveRuns).toHaveLength(1);
    expect(state.liveRuns[0].thread_id).toBe('t-2');
    expect(state.forceStoppingThreadIds.has('t-1')).toBe(false);
  });

  it('keeps the run and says why when nothing was stopped', async () => {
    useUIStore.setState({ toasts: [] });
    vi.mocked(observabilityApi.forceStopRun).mockResolvedValue({
      stopped: false, outcome: 'failed', thread_id: 't-1', in_memory_cancelled: false,
      message: 'I could not find out whether this was stopped. Please try again.',
    });

    await useObservabilityStore.getState().forceStopRun('t-1');

    expect(useObservabilityStore.getState().liveRuns).toHaveLength(2);
    expect(useUIStore.getState().toasts).toMatchObject([
      { message: 'I could not find out whether this was stopped. Please try again.', type: 'error' },
    ]);
  });

  // The route sends no message whenever `stopped` is true.
  it.each([
    ['not_yet', true, 2, 'Stop requested. The run ends soon.'],
    ['not_begun', true, 2, 'Stop requested. The run ends soon.'],
    ['over', false, 1, 'This run was already over.'],
    ['nothing', false, 1, 'This run was already over.'],
  ] as const)('says what an accepted stop did: %s', async (outcome, in_memory_cancelled, left, message) => {
    useUIStore.setState({ toasts: [] });
    vi.mocked(observabilityApi.forceStopRun).mockResolvedValue({
      stopped: true, outcome, thread_id: 't-1', in_memory_cancelled, message: '',
    });

    await useObservabilityStore.getState().forceStopRun('t-1');

    expect(useObservabilityStore.getState().liveRuns).toHaveLength(left);
    expect(useUIStore.getState().toasts).toMatchObject([{ message, type: 'info' }]);
  });

  it('tells why the request failed', async () => {
    useUIStore.setState({ toasts: [] });
    vi.mocked(observabilityApi.forceStopRun).mockRejectedValue(new Error('Failed to force-stop workflow run'));

    await useObservabilityStore.getState().forceStopRun('t-1');

    expect(useObservabilityStore.getState().liveRuns).toHaveLength(2);
    expect(useUIStore.getState().toasts[0].message).toBe('Failed to force-stop workflow run');
  });

  it('tracks stopping thread id during the request', async () => {
    let resolveStop!: (v: { stopped: boolean; thread_id: string; in_memory_cancelled: boolean; message: string; outcome: 'ended' }) => void;
    const promise = new Promise<{ stopped: boolean; thread_id: string; in_memory_cancelled: boolean; message: string; outcome: 'ended' }>((r) => {
      resolveStop = r;
    });
    vi.mocked(observabilityApi.forceStopRun).mockReturnValue(promise);

    const stopPromise = useObservabilityStore.getState().forceStopRun('t-1');
    expect(useObservabilityStore.getState().forceStoppingThreadIds.has('t-1')).toBe(true);

    resolveStop({ stopped: true, outcome: 'ended', thread_id: 't-1', in_memory_cancelled: true, message: '' });
    await stopPromise;

    expect(useObservabilityStore.getState().forceStoppingThreadIds.has('t-1')).toBe(false);
  });

  it('clears stopping state even on API error', async () => {
    vi.mocked(observabilityApi.forceStopRun).mockRejectedValue(new Error('fail'));

    await useObservabilityStore.getState().forceStopRun('t-1').catch(() => {});

    expect(useObservabilityStore.getState().forceStoppingThreadIds.has('t-1')).toBe(false);
  });
});

describe('date helpers', () => {
  it('today returns current UTC date in YYYY-MM-DD format', () => {
    const result = today();
    expect(result).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(result).toBe(new Date().toISOString().slice(0, 10));
  });

  it('daysAgo returns a past UTC date in YYYY-MM-DD format', () => {
    const result = daysAgo(7);
    expect(result).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    const expected = new Date();
    expected.setDate(expected.getDate() - 7);
    expect(result).toBe(expected.toISOString().slice(0, 10));
  });
});
