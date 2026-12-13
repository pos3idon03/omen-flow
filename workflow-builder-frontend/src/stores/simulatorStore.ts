import { create } from 'zustand';
import type { Attachment } from '../types/execution';
import type {
  GoldenScenario,
  AccuracyRun,
  AccuracyRunListItem,
  RunProgressEvent,
} from '../types/simulator';
import * as api from '../api/workflowAccuracy';
import { NO_LAST_EVENT } from '../utils/failedRequest';

interface RunProgress {
  completed: number;
  total: number;
  currentScenario: string;
}

interface SimulatorStore {
  selectedWorkflowId: string | null;
  scenarios: GoldenScenario[];
  runs: AccuracyRunListItem[];
  currentRun: AccuracyRun | null;
  loading: boolean;
  running: boolean;
  runProgress: RunProgress | null;
  error: string | null;

  selectWorkflow: (id: string | null) => void;
  fetchScenarios: (workflowId: string) => Promise<void>;
  addScenario: (
    workflowId: string,
    input_message: string,
    expected_output: string,
    tags?: string[],
    input_attachments?: Attachment[],
    expected_output_attachments?: Attachment[],
  ) => Promise<GoldenScenario>;
  deleteScenario: (workflowId: string, scenarioId: string) => Promise<void>;
  startRun: (workflowId: string, runLabel?: string) => Promise<void>;
  fetchRuns: (workflowId: string) => Promise<void>;
  fetchRun: (workflowId: string, runId: string) => Promise<void>;
  setBaseline: (workflowId: string, runId: string) => Promise<void>;
  clearRun: () => void;
}

export const useSimulatorStore = create<SimulatorStore>((set, get) => ({
  selectedWorkflowId: null,
  scenarios: [],
  runs: [],
  currentRun: null,
  loading: false,
  running: false,
  runProgress: null,
  error: null,

  selectWorkflow: (id) => set({ selectedWorkflowId: id, scenarios: [], runs: [], currentRun: null }),

  fetchScenarios: async (workflowId) => {
    set({ loading: true, error: null });
    try {
      const scenarios = await api.listScenarios(workflowId);
      set({ scenarios, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  addScenario: async (workflowId, input_message, expected_output, tags, input_attachments, expected_output_attachments) => {
    const scenario = await api.addScenario(workflowId, {
      input_message,
      expected_output,
      tags,
      input_attachments,
      expected_output_attachments,
    });
    set({ scenarios: [...get().scenarios, scenario] });
    return scenario;
  },

  deleteScenario: async (workflowId, scenarioId) => {
    await api.deleteScenario(workflowId, scenarioId);
    set({ scenarios: get().scenarios.filter((s) => s.id !== scenarioId) });
  },

  startRun: async (workflowId, runLabel) => {
    set({ running: true, runProgress: { completed: 0, total: 0, currentScenario: '' }, error: null, currentRun: null });

    try {
      await api.startAccuracyRun(workflowId, (event: RunProgressEvent) => {
        switch (event.type) {
          case 'run_started':
            set({ runProgress: { completed: 0, total: event.total ?? 0, currentScenario: '' } });
            break;
          case 'progress':
            set({
              runProgress: {
                completed: event.completed ?? 0,
                total: event.total ?? 0,
                currentScenario: event.current_scenario ?? '',
              },
            });
            break;
          case 'scenario_result':
            set((state) => ({
              runProgress: state.runProgress
                ? { ...state.runProgress, completed: (event.index ?? 0) + 1 }
                : null,
            }));
            break;
          case 'done':
            if (event.run_id) {
              get().fetchRun(workflowId, event.run_id);
            }
            set({ running: false, runProgress: null });
            break;
          case 'error':
            set({ running: false, runProgress: null, error: event.message ?? 'Run failed' });
            break;
        }
      }, { run_label: runLabel });
      if (get().running) throw new Error(NO_LAST_EVENT);
    } catch (err) {
      set({ running: false, runProgress: null, error: (err as Error).message });
    }
  },

  fetchRuns: async (workflowId) => {
    set({ loading: true, error: null });
    try {
      const runs = await api.listAccuracyRuns(workflowId);
      set({ runs, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  fetchRun: async (workflowId, runId) => {
    try {
      const run = await api.getAccuracyRun(workflowId, runId);
      set({ currentRun: run });
    } catch (err) {
      set({ error: (err as Error).message });
    }
  },

  setBaseline: async (workflowId, runId) => {
    await api.setBaseline(workflowId, runId);
    set({
      runs: get().runs.map((r) => ({ ...r, is_baseline: r.id === runId })),
    });
  },

  clearRun: () => set({ currentRun: null }),
}));
