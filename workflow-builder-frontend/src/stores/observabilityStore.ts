import { create } from 'zustand';
import type {
  UsageSummary,
  TokenUsagePoint,
  ModelUsage,
  WorkflowUsage,
  AgentUsage,
  OtherUsage,
  WorkflowListItem,
  AgentListItem,
  LiveRunItem,
} from '../types/observability';
import { useUIStore } from './uiStore';
import * as observabilityApi from '../api/observability';

export function daysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

export function today(): string {
  return new Date().toISOString().slice(0, 10);
}

interface ObservabilityStore {
  summary: UsageSummary | null;
  tokenUsageOverTime: TokenUsagePoint[];
  granularity: string;
  usageByModel: ModelUsage[];
  usageByWorkflow: WorkflowUsage[];
  usageByAgent: AgentUsage[];
  usageOther: OtherUsage[];
  workflows: WorkflowListItem[];
  workflowsTotal: number;
  agents: AgentListItem[];
  agentsTotal: number;

  summaryLoading: boolean;
  tokenUsageLoading: boolean;
  usageByModelLoading: boolean;
  usageByWorkflowLoading: boolean;
  usageByAgentLoading: boolean;
  usageOtherLoading: boolean;
  workflowsLoading: boolean;
  agentsLoading: boolean;

  error: string | null;
  startDate: string;
  endDate: string;

  liveRuns: LiveRunItem[];
  liveRunsLoading: boolean;
  forceStoppingThreadIds: Set<string>;

  fetchAll: (startDate?: string, endDate?: string) => void;
  setDateRange: (start: string, end: string) => void;
  fetchLiveRuns: () => Promise<void>;
  forceStopRun: (threadId: string) => Promise<void>;
}

export const useAnyLoading = () =>
  useObservabilityStore(
    (s) =>
      s.summaryLoading ||
      s.tokenUsageLoading ||
      s.usageByModelLoading ||
      s.usageByWorkflowLoading ||
      s.usageByAgentLoading ||
      s.usageOtherLoading ||
      s.workflowsLoading ||
      s.agentsLoading,
  );

export const useObservabilityStore = create<ObservabilityStore>((set, get) => ({
  summary: null,
  tokenUsageOverTime: [],
  granularity: 'day',
  usageByModel: [],
  usageByWorkflow: [],
  usageByAgent: [],
  usageOther: [],
  workflows: [],
  workflowsTotal: 0,
  agents: [],
  agentsTotal: 0,

  summaryLoading: false,
  tokenUsageLoading: false,
  usageByModelLoading: false,
  usageByWorkflowLoading: false,
  usageByAgentLoading: false,
  usageOtherLoading: false,
  workflowsLoading: false,
  agentsLoading: false,

  error: null,
  startDate: daysAgo(7),
  endDate: today(),

  liveRuns: [],
  liveRunsLoading: false,
  forceStoppingThreadIds: new Set(),

  fetchAll: (startDate?: string, endDate?: string) => {
    const sd = startDate ?? get().startDate;
    const ed = endDate ?? get().endDate;

    set({
      summaryLoading: true,
      tokenUsageLoading: true,
      usageByModelLoading: true,
      usageByWorkflowLoading: true,
      usageByAgentLoading: true,
      usageOtherLoading: true,
      workflowsLoading: true,
      agentsLoading: true,
      error: null,
      startDate: sd,
      endDate: ed,
    });

    observabilityApi
      .fetchUsageSummary(sd, ed)
      .then((summary) => set({ summary, summaryLoading: false }))
      .catch((err) => set({ error: (err as Error).message, summaryLoading: false }));

    observabilityApi
      .fetchTokenUsageOverTime(sd, ed)
      .then((tokenUsage) =>
        set({
          tokenUsageOverTime: tokenUsage.data,
          granularity: tokenUsage.granularity,
          tokenUsageLoading: false,
        }),
      )
      .catch((err) => set({ error: (err as Error).message, tokenUsageLoading: false }));

    observabilityApi
      .fetchUsageByModel(sd, ed)
      .then((byModel) => set({ usageByModel: byModel.data, usageByModelLoading: false }))
      .catch((err) => set({ error: (err as Error).message, usageByModelLoading: false }));

    observabilityApi
      .fetchUsageByWorkflow(sd, ed)
      .then((byWorkflow) =>
        set({ usageByWorkflow: byWorkflow.data, usageByWorkflowLoading: false }),
      )
      .catch((err) => set({ error: (err as Error).message, usageByWorkflowLoading: false }));

    observabilityApi
      .fetchUsageByAgent(sd, ed)
      .then((byAgent) => set({ usageByAgent: byAgent.data, usageByAgentLoading: false }))
      .catch((err) => set({ error: (err as Error).message, usageByAgentLoading: false }));

    observabilityApi
      .fetchUsageOther(sd, ed)
      .then((other) => set({ usageOther: other.data, usageOtherLoading: false }))
      .catch((err) => set({ error: (err as Error).message, usageOtherLoading: false }));

    observabilityApi
      .fetchWorkflows(sd, ed)
      .then((wfList) =>
        set({ workflows: wfList.data, workflowsTotal: wfList.total, workflowsLoading: false }),
      )
      .catch((err) => set({ error: (err as Error).message, workflowsLoading: false }));

    observabilityApi
      .fetchAgents(sd, ed)
      .then((agentList) =>
        set({ agents: agentList.data, agentsTotal: agentList.total, agentsLoading: false }),
      )
      .catch((err) => set({ error: (err as Error).message, agentsLoading: false }));
  },

  setDateRange: (start: string, end: string) => {
    set({ startDate: start, endDate: end });
  },

  fetchLiveRuns: async () => {
    set({ liveRunsLoading: true });
    try {
      const resp = await observabilityApi.fetchLiveRuns();
      set({ liveRuns: resp.data, liveRunsLoading: false });
    } catch {
      set({ liveRunsLoading: false });
    }
  },

  forceStopRun: async (threadId: string) => {
    const next = new Set(get().forceStoppingThreadIds);
    next.add(threadId);
    set({ forceStoppingThreadIds: next });
    try {
      const result = await observabilityApi.forceStopRun(threadId);
      const over = result.outcome === 'over' || result.outcome === 'nothing';
      if (over || result.outcome === 'ended') {
        set({ liveRuns: get().liveRuns.filter((r) => r.thread_id !== threadId) });
      }
      // The server sends a message only when it did not accept the stop.
      const { addToast } = useUIStore.getState();
      if (over) addToast('This run was already over.', 'info');
      else if (result.outcome === 'not_yet' || result.outcome === 'not_begun') {
        addToast('Stop requested. The run ends soon.', 'info');
      } else if (result.outcome !== 'ended') {
        addToast(result.message || 'Nothing was stopped.', 'error');
      }
    } catch (err) {
      useUIStore.getState().addToast((err as Error).message, 'error');
    } finally {
      const updated = new Set(get().forceStoppingThreadIds);
      updated.delete(threadId);
      set({ forceStoppingThreadIds: updated });
    }
  },
}));
