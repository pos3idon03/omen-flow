import { create } from 'zustand';
import * as api from '../api/simulator';
import { NO_LAST_EVENT } from '../utils/failedRequest';
import type {
  SimulatorSuite,
  SimulatorRun,
  EvaluatorRule,
  SimulatorScenario,
  RunProgressEvent,
  StaticAnalysisResult,
  HealthScore,
} from '../api/simulator';

interface RunProgress {
  completed: number;
  total: number;
  currentScenario: string;
}

export interface LiveLogEntry {
  timestamp: string;
  type: 'info' | 'progress' | 'result' | 'analysis' | 'error';
  message: string;
}

interface SimulatorV2Store {
  // Entity selection
  entityType: 'workflow' | 'agent';
  entityId: string | null;
  entityName: string;

  // Suites
  suites: SimulatorSuite[];
  currentSuite: SimulatorSuite | null;
  loading: boolean;
  error: string | null;

  // Run state
  runs: SimulatorRun[];
  currentRun: SimulatorRun | null;
  running: boolean;
  runProgress: RunProgress | null;
  liveLog: LiveLogEntry[];

  // Static analysis
  staticAnalysis: StaticAnalysisResult | null;
  analyzingStatic: boolean;

  // Health
  healthScore: HealthScore | null;

  // Actions
  setEntity: (type: 'workflow' | 'agent', id: string, name: string) => void;
  fetchSuites: () => Promise<void>;
  createSuite: (name: string, description?: string) => Promise<SimulatorSuite>;
  selectSuite: (suiteId: string) => Promise<void>;
  updateSuite: (suiteId: string, data: Partial<{
    name: string;
    description: string;
    scenarios: SimulatorScenario[];
    evaluators: EvaluatorRule[];
  }>) => Promise<void>;
  deleteSuite: (suiteId: string) => Promise<void>;
  addScenario: (scenario: SimulatorScenario) => Promise<void>;
  removeScenario: (index: number) => Promise<void>;
  addEvaluator: (evaluator: EvaluatorRule) => Promise<void>;
  removeEvaluator: (index: number) => Promise<void>;
  /** Resolves to whether the run came to its end. If not, `error` says why. */
  startRun: (runLabel?: string) => Promise<boolean>;
  fetchRuns: () => Promise<void>;
  fetchRun: (runId: string) => Promise<void>;
  setBaseline: (runId: string) => Promise<void>;
  runStaticAnalysis: () => Promise<void>;
  fetchHealthScore: () => Promise<void>;
  exportToPhoenix: (runId: string) => Promise<string | null>;
  clearError: () => void;
}

export const useSimulatorV2Store = create<SimulatorV2Store>((set, get) => ({
  entityType: 'workflow',
  entityId: null,
  entityName: '',

  suites: [],
  currentSuite: null,
  loading: false,
  error: null,

  runs: [],
  currentRun: null,
  running: false,
  runProgress: null,
  liveLog: [],

  staticAnalysis: null,
  analyzingStatic: false,

  healthScore: null,

  setEntity: (type, id, name) => {
    set({
      entityType: type,
      entityId: id,
      entityName: name,
      suites: [],
      currentSuite: null,
      runs: [],
      currentRun: null,
      staticAnalysis: null,
      healthScore: null,
    });
  },

  fetchSuites: async () => {
    const { entityType, entityId } = get();
    if (!entityId) return;
    set({ loading: true, error: null });
    try {
      const suites = await api.listSuites({ entity_type: entityType, entity_id: entityId });
      set({ suites, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createSuite: async (name, description) => {
    const { entityType, entityId } = get();
    if (!entityId) throw new Error('No entity selected');
    const suite = await api.createSuite({
      entity_type: entityType,
      entity_id: entityId,
      name,
      description,
    });
    set({ suites: [...get().suites, suite], currentSuite: suite });
    return suite;
  },

  selectSuite: async (suiteId) => {
    set({ loading: true });
    try {
      const suite = await api.getSuite(suiteId);
      set({ currentSuite: suite, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  updateSuite: async (suiteId, data) => {
    const updated = await api.updateSuite(suiteId, data);
    set({
      currentSuite: updated,
      suites: get().suites.map((s) => (s.id === suiteId ? updated : s)),
    });
  },

  deleteSuite: async (suiteId) => {
    await api.deleteSuite(suiteId);
    set({
      suites: get().suites.filter((s) => s.id !== suiteId),
      currentSuite: get().currentSuite?.id === suiteId ? null : get().currentSuite,
    });
  },

  addScenario: async (scenario) => {
    const suite = get().currentSuite;
    if (!suite) return;
    const scenarios = [...suite.scenarios, scenario];
    await get().updateSuite(suite.id, { scenarios });
  },

  removeScenario: async (index) => {
    const suite = get().currentSuite;
    if (!suite) return;
    const scenarios = suite.scenarios.filter((_, i) => i !== index);
    await get().updateSuite(suite.id, { scenarios });
  },

  addEvaluator: async (evaluator) => {
    const suite = get().currentSuite;
    if (!suite) return;
    const evaluators = [...suite.evaluators, evaluator];
    await get().updateSuite(suite.id, { evaluators });
  },

  removeEvaluator: async (index) => {
    const suite = get().currentSuite;
    if (!suite) return;
    const evaluators = suite.evaluators.filter((_, i) => i !== index);
    await get().updateSuite(suite.id, { evaluators });
  },

  startRun: async (runLabel) => {
    const suite = get().currentSuite;
    if (!suite) return false;
    let isComplete = false;
    const now = () => new Date().toLocaleTimeString();
    const log = (type: LiveLogEntry['type'], message: string) => {
      set((state) => ({ liveLog: [...state.liveLog, { timestamp: now(), type, message }] }));
    };

    set({ running: true, runProgress: { completed: 0, total: 0, currentScenario: '' }, error: null, currentRun: null, liveLog: [] });
    log('info', 'Starting test suite run...');

    try {
      await api.startSuiteRun(suite.id, (event: RunProgressEvent) => {
        switch (event.type) {
          case 'run_started':
            set({ runProgress: { completed: 0, total: event.total ?? 0, currentScenario: '' } });
            log('info', `Run started: ${event.total} scenario(s) to execute`);
            break;
          case 'static_analysis':
            log('analysis', `Static analysis: ${event.passed ? 'PASSED' : 'ISSUES FOUND'} (${event.error_count ?? 0} errors, ${event.warning_count ?? 0} warnings)`);
            break;
          case 'progress':
            set({
              runProgress: {
                completed: event.completed ?? 0,
                total: event.total ?? 0,
                currentScenario: event.current_scenario ?? '',
              },
            });
            log('progress', `Executing scenario ${(event.completed ?? 0) + 1}/${event.total}: "${event.current_scenario ?? ''}"`);
            break;
          case 'scenario_result':
            set((state) => ({
              runProgress: state.runProgress
                ? { ...state.runProgress, completed: (event.index ?? 0) + 1 }
                : null,
            }));
            log('result', `Scenario ${(event.index ?? 0) + 1}: ${event.passed ? 'PASSED' : 'FAILED'} (score: ${((event.score ?? 0) * 100).toFixed(0)}%, ${event.tool_count ?? 0} tool calls, ${event.latency_s?.toFixed(1)}s)`);
            break;
          case 'done':
            isComplete = true;
            if (event.run_id) {
              get().fetchRun(event.run_id);
            }
            log('info', `Run complete! Health score: ${event.health_score?.toFixed(0) ?? event.overall_score?.toFixed(0) ?? '-'}% (${event.passed}/${event.total} passed)`);
            set({ running: false, runProgress: null });
            break;
          case 'error':
            log('error', event.message ?? 'Run failed');
            set({ running: false, runProgress: null, error: event.message ?? 'Run failed' });
            break;
        }
      }, { run_label: runLabel });
      if (get().running) throw new Error(NO_LAST_EVENT);
    } catch (err) {
      log('error', (err as Error).message);
      set({ running: false, runProgress: null, error: (err as Error).message });
    }
    return isComplete;
  },

  fetchRuns: async () => {
    const { entityId } = get();
    if (!entityId) return;
    set({ loading: true, error: null });
    try {
      const runs = await api.listRuns({ entity_id: entityId });
      set({ runs, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  fetchRun: async (runId) => {
    try {
      const run = await api.getRun(runId);
      set({ currentRun: run });
    } catch (err) {
      set({ error: (err as Error).message });
    }
  },

  setBaseline: async (runId) => {
    await api.setBaseline(runId);
    set({
      runs: get().runs.map((r) => ({ ...r, is_baseline: r.id === runId })),
    });
  },

  runStaticAnalysis: async () => {
    const { entityType, entityId } = get();
    if (!entityId) return;
    set({ analyzingStatic: true, error: null });
    try {
      const result = await api.runStaticAnalysis(entityType, entityId);
      set({ staticAnalysis: result, analyzingStatic: false });
    } catch (err) {
      set({ error: (err as Error).message, analyzingStatic: false });
    }
  },

  fetchHealthScore: async () => {
    const { entityType, entityId } = get();
    if (!entityId) return;
    try {
      const health = await api.getHealthScore(entityType, entityId);
      set({ healthScore: health });
    } catch (err) {
      // non-fatal
    }
  },

  exportToPhoenix: async (runId) => {
    try {
      const result = await api.exportToPhoenix(runId);
      return result.phoenix_project ?? null;
    } catch {
      return null;
    }
  },

  clearError: () => set({ error: null }),
}));
