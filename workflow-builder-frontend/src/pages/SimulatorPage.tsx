import { useEffect, useState, useCallback, useRef } from 'react';
import { useCanBuild } from '../hooks/useRole';
import { useOnce } from '../hooks/useOnce';
import { useWorkflowStore } from '../stores/workflowStore';
import { useAgentStore } from '../stores/agentStore';
import { useSimulatorV2Store } from '../stores/simulatorV2Store';
import { useUIStore } from '../stores/uiStore';
import type { EvaluatorRule, SimulatorScenario } from '../api/simulator';
import { getAgent } from '../api/agents';
import { listLLMConfigs } from '../api/llm';
import { getWorkflow } from '../api/workflows';
import type { InlineLLMConfig } from '../types/node';
import { makesMedia } from '../utils/mediaModels';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import {
  Play,
  Plus,
  Trash2,
  Loader2,
  History,
  ChevronDown,
  ChevronUp,
  CheckCircle2,
  XCircle,
  FlaskConical,
  Shield,
  Activity,
  BarChart3,
  AlertTriangle,
  Info,
  Zap,
  Target,
  ExternalLink,
} from 'lucide-react';

type Tab = 'suite' | 'run' | 'scorecard' | 'analysis' | 'history';

const EVALUATOR_TYPES = [
  { value: 'tool_presence', label: 'Tool Presence', description: 'Check a specific tool was called' },
  { value: 'tool_sequence', label: 'Tool Sequence', description: 'Verify call order' },
  { value: 'argument_check', label: 'Argument Check', description: 'Validate tool arguments' },
  { value: 'format', label: 'Format Validation', description: 'Regex pattern check' },
  { value: 'security', label: 'Security Check', description: 'Credential/PII detection' },
  { value: 'language', label: 'Language Check', description: 'Verify output language' },
  { value: 'output_check', label: 'Output Check', description: 'Validate final output' },
];

export default function SimulatorPage() {
  const addToast = useUIStore((s) => s.addToast);
  const workflows = useWorkflowStore((s) => s.workflows);
  const fetchWorkflows = useWorkflowStore((s) => s.fetchWorkflows);
  const agents = useAgentStore((s) => s.agents);
  const fetchAgents = useAgentStore((s) => s.fetchAgents);

  const store = useSimulatorV2Store();
  const canBuild = useCanBuild();
  const [tab, setTab] = useState<Tab>('suite');

  useEffect(() => {
    fetchWorkflows();
    fetchAgents();
  }, [fetchWorkflows, fetchAgents]);

  useEffect(() => {
    if (store.entityId) {
      store.fetchSuites();
      store.fetchHealthScore();
    }
  }, [store.entityId]);

  useEffect(() => {
    if (store.error) {
      addToast(store.error, 'error');
      store.clearError();
    }
  }, [store.error, addToast]);

  const handleEntitySelect = useCallback((type: 'workflow' | 'agent', id: string, name: string) => {
    store.setEntity(type, id, name);
  }, []);

  return (
    <div className="flex-1 flex flex-col min-h-0">
      <TopBar title="Simulator V2" subtitle="Automated Trajectory Validation Platform" />

      <div className="flex-1 overflow-y-auto p-4 md:p-6 space-y-6">
        {/* Entity Selector */}
        <EntitySelector
          workflows={workflows}
          agents={agents}
          selectedType={store.entityType}
          selectedId={store.entityId}
          onSelect={handleEntitySelect}
        />
        <p className="text-sm text-ink-muted">
          Tools are always replaced by mocks here, so a run sends and changes nothing for real.
        </p>

        {store.entityId && (
          <>
            {/* Health Score Badge */}
            {store.healthScore?.health_score != null && (
              <HealthBadge score={store.healthScore.health_score} lastRun={store.healthScore.last_run} />
            )}

            {/* Tab Navigation */}
            <div className="flex gap-2 border-b border-line pb-2">
              <TabButton active={tab === 'suite'} onClick={() => setTab('suite')} icon={<FlaskConical size={14} />} label="Suite Builder" />
              {canBuild && <TabButton active={tab === 'run'} onClick={() => setTab('run')} icon={<Play size={14} />} label="Run" />}
              <TabButton active={tab === 'scorecard'} onClick={() => setTab('scorecard')} icon={<BarChart3 size={14} />} label="Scorecard" />
              <TabButton active={tab === 'analysis'} onClick={() => setTab('analysis')} icon={<Shield size={14} />} label="Analysis" />
              <TabButton active={tab === 'history'} onClick={() => setTab('history')} icon={<History size={14} />} label="History" />
            </div>

            {tab === 'suite' && <SuiteBuilderTab />}
            {tab === 'run' && canBuild && <RunTab />}
            {tab === 'scorecard' && <ScorecardTab />}
            {tab === 'analysis' && <AnalysisTab />}
            {tab === 'history' && <HistoryTab />}
          </>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function TabButton({ active, onClick, icon, label }: { active: boolean; onClick: () => void; icon: React.ReactNode; label: string }) {
  return (
    <button
      className={`flex items-center gap-1.5 px-3 py-1.5 text-sm rounded-md transition-colors ${
        active ? 'bg-accent-soft text-accent-ink border border-accent/40' : 'text-ink-muted hover:text-ink hover:bg-surface-sunken/60'
      }`}
      onClick={onClick}
    >
      {icon} {label}
    </button>
  );
}

function EntitySelector({
  workflows,
  agents,
  selectedType,
  selectedId,
  onSelect,
}: {
  workflows: any[];
  agents: any[];
  selectedType: string;
  selectedId: string | null;
  onSelect: (type: 'workflow' | 'agent', id: string, name: string) => void;
}) {
  const [entityType, setEntityType] = useState<'workflow' | 'agent'>(selectedType as any);

  return (
    <div className="flex gap-4 items-end">
      <div>
        <label className="block text-xs font-medium text-ink-muted mb-1">Type</label>
        <select
          className="field"
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as any)}
        >
          <option value="workflow">Workflow</option>
          <option value="agent">Agent</option>
        </select>
      </div>
      <div className="flex-1 max-w-md">
        <label className="block text-xs font-medium text-ink-muted mb-1">
          Select {entityType === 'workflow' ? 'Workflow' : 'Agent'}
        </label>
        <select
          className="field w-full"
          value={selectedId ?? ''}
          onChange={(e) => {
            const id = e.target.value;
            const items = entityType === 'workflow' ? workflows : agents;
            const item = items.find((i: any) => i.id === id);
            if (item) onSelect(entityType, id, item.name);
          }}
        >
          <option value="">-- Choose --</option>
          {(entityType === 'workflow' ? workflows : agents).map((item: any) => (
            <option key={item.id} value={item.id}>{item.name}</option>
          ))}
        </select>
      </div>
    </div>
  );
}

function HealthBadge({ score, lastRun }: { score: number; lastRun: any }) {
  const color = score >= 80 ? 'green' : score >= 50 ? 'yellow' : 'red';
  return (
    <div className={`inline-flex items-center gap-3 px-4 py-2 rounded-lg border border-${color}-500/30 bg-${color}-900/10`}>
      <div className={`text-2xl font-semibold text-${color}-400`}>{score.toFixed(0)}%</div>
      <div className="text-xs text-ink-muted">
        <div>Health Score</div>
        {lastRun && <div>{lastRun.passed}/{lastRun.total_scenarios} passed</div>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Suite Builder Tab
// ---------------------------------------------------------------------------

function SuiteBuilderTab() {
  const store = useSimulatorV2Store();
  const canBuild = useCanBuild();
  const addToast = useUIStore((s) => s.addToast);
  const [newSuiteName, setNewSuiteName] = useState('');
  const [newScenarioInput, setNewScenarioInput] = useState('');
  const [newScenarioExpected, setNewScenarioExpected] = useState('');
  const [evalType, setEvalType] = useState('tool_presence');
  const [evalConfig, setEvalConfig] = useState('');

  const { once, busy } = useOnce();

  const handleCreateSuite = () =>
    once('suite', async () => {
      if (!newSuiteName.trim()) return;
      try {
        await store.createSuite(newSuiteName.trim());
        setNewSuiteName('');
        addToast('Suite created', 'success');
      } catch (err) {
        addToast((err as Error).message, 'error');
      }
    });

  const handleAddScenario = async () => {
    if (!newScenarioInput.trim()) return;
    try {
      await store.addScenario({
        input_message: newScenarioInput.trim(),
        expected_output: newScenarioExpected.trim(),
        tags: [],
      });
      setNewScenarioInput('');
      setNewScenarioExpected('');
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  };

  const handleAddEvaluator = async () => {
    try {
      const config = evalConfig.trim() ? JSON.parse(evalConfig) : {};
      const rule: EvaluatorRule = { type: evalType, ...config };
      await store.addEvaluator(rule);
      setEvalConfig('');
      addToast('Evaluator added', 'success');
    } catch (err) {
      addToast(`Invalid config: ${(err as Error).message}`, 'error');
    }
  };

  return (
    <div className="space-y-6">
      {/* Suite selector / creator */}
      <div className="flex gap-3 items-end">
        {store.suites.length > 0 && (
          <div className="flex-1">
            <label className="block text-xs font-medium text-ink-muted mb-1">Select Suite</label>
            <select
              className="field w-full"
              value={store.currentSuite?.id ?? ''}
              onChange={(e) => e.target.value && store.selectSuite(e.target.value)}
            >
              <option value="">-- Select --</option>
              {store.suites.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          </div>
        )}
        {canBuild && (
          <div className="flex gap-2 items-end">
            <input
              className="field text-sm"
              placeholder="New suite name"
              value={newSuiteName}
              onChange={(e) => setNewSuiteName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleCreateSuite()}
            />
            <Button size="sm" variant="secondary" onClick={handleCreateSuite} disabled={busy.has('suite')}>
              <Plus size={14} /> Create
            </Button>
          </div>
        )}
      </div>

      {!canBuild && store.suites.length === 0 && <p className="text-sm text-ink-muted">No suites yet.</p>}

      {store.currentSuite && (
        <>
          {/* Scenarios */}
          <section>
            <h3 className="text-lg font-semibold text-ink mb-2">
              Test Scenarios
              <span className="text-xs font-normal text-ink-subtle ml-2">
                ({store.currentSuite.scenarios.length}/50)
              </span>
            </h3>

            <div className="space-y-2">
              {store.currentSuite.scenarios.map((s, idx) => (
                <div key={idx} className="grid grid-cols-[1fr_1fr_auto] gap-3 items-center">
                  <div className="text-sm text-ink-muted truncate bg-surface-sunken/60 rounded px-3 py-2">
                    {s.input_message}
                  </div>
                  <div className="text-sm text-ink-muted truncate bg-surface-sunken/60 rounded px-3 py-2">
                    {s.expected_output || '(no expected output)'}
                  </div>
                  {canBuild && (
                    <Button size="sm" variant="ghost" aria-label={`Remove scenario ${idx + 1}`} onClick={() => store.removeScenario(idx)}>
                      <Trash2 size={12} />
                    </Button>
                  )}
                </div>
              ))}
            </div>

            {canBuild && (
              <div className="grid grid-cols-[1fr_1fr_auto] gap-3 items-end mt-3">
                <input
                  className="field text-sm"
                  placeholder="Input message"
                  value={newScenarioInput}
                  onChange={(e) => setNewScenarioInput(e.target.value)}
                />
                <input
                  className="field text-sm"
                  placeholder="Expected output (optional)"
                  value={newScenarioExpected}
                  onChange={(e) => setNewScenarioExpected(e.target.value)}
                />
                <Button size="sm" variant="secondary" aria-label="Add scenario" onClick={handleAddScenario}>
                  <Plus size={14} />
                </Button>
              </div>
            )}
          </section>

          {/* Evaluators */}
          <section>
            <h3 className="text-lg font-semibold text-ink mb-2">
              Evaluation Rules
              <span className="text-xs font-normal text-ink-subtle ml-2">
                ({store.currentSuite.evaluators.length} rules)
              </span>
            </h3>

            <div className="space-y-2">
              {store.currentSuite.evaluators.map((e, idx) => (
                <div key={idx} className="flex items-center justify-between bg-surface-sunken/60 rounded px-3 py-2">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-mono bg-surface-sunken/60 px-2 py-0.5 rounded text-accent-ink">
                      {e.type}
                    </span>
                    <span className="text-sm text-ink-muted">
                      {e.tool_name && `tool: ${e.tool_name}`}
                      {e.pattern && `pattern: ${e.pattern}`}
                      {e.expected && `lang: ${e.expected}`}
                      {e.check && `check: ${e.check}`}
                    </span>
                  </div>
                  {canBuild && (
                    <Button size="sm" variant="ghost" aria-label={`Remove rule ${idx + 1}`} onClick={() => store.removeEvaluator(idx)}>
                      <Trash2 size={12} />
                    </Button>
                  )}
                </div>
              ))}
            </div>

            {canBuild && (
              <div className="flex gap-3 items-end mt-3">
                <div>
                  <label className="block text-xs text-ink-muted mb-1">Type</label>
                  <select
                    className="field text-sm"
                    value={evalType}
                    onChange={(e) => setEvalType(e.target.value)}
                  >
                    {EVALUATOR_TYPES.map((t) => (
                      <option key={t.value} value={t.value}>{t.label}</option>
                    ))}
                  </select>
                </div>
                <div className="flex-1">
                  <label className="block text-xs text-ink-muted mb-1">
                    Config JSON (e.g. {`{"tool_name": "searxng_search"}`})
                  </label>
                  <input
                    className="field text-sm w-full"
                    placeholder='{"tool_name": "...", "field": "..."}'
                    value={evalConfig}
                    onChange={(e) => setEvalConfig(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleAddEvaluator()}
                  />
                </div>
                <Button size="sm" variant="secondary" onClick={handleAddEvaluator}>
                  <Plus size={14} /> Add
                </Button>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Run Tab
// ---------------------------------------------------------------------------

/** Whether a test makes real images or videos. Also true when that could not be looked up. */
function useMakesMedia(type: 'workflow' | 'agent', id: string | null) {
  const [makes, setMakes] = useState(false);
  useEffect(() => {
    if (!id) return;
    let gone = false;
    setMakes(false);
    const steps = type === 'workflow' ? getWorkflow(id).then((w) => w.nodes) : getAgent(id).then((a) => [a]);
    Promise.all([steps, listLLMConfigs()])
      .then(([all, configs]) => all.some((s) => makesMedia(s.config?.llm_config as InlineLLMConfig | undefined, configs)))
      .catch(() => true)
      .then((found) => { if (!gone) setMakes(found); });
    return () => { gone = true; };
  }, [type, id]);
  return makes;
}

function RunTab() {
  const store = useSimulatorV2Store();
  const isCharged = useMakesMedia(store.entityType, store.entityId);
  const addToast = useUIStore((s) => s.addToast);
  const logEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [store.liveLog.length]);

  const handleRun = async () => {
    if (!store.currentSuite) {
      addToast('Select a test suite first', 'error');
      return;
    }
    if (store.currentSuite.scenarios.length === 0) {
      addToast('Add at least one scenario', 'error');
      return;
    }
    if (await store.startRun()) addToast('Run complete', 'success');
    store.fetchRuns();
    store.fetchHealthScore();
  };

  const progressPct = store.runProgress && store.runProgress.total > 0
    ? Math.round((store.runProgress.completed / store.runProgress.total) * 100)
    : 0;

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <div className="flex items-center gap-4">
          <Button
            onClick={handleRun}
            disabled={store.running || !store.currentSuite}
            aria-describedby={isCharged ? 'run-cost-note' : undefined}
          >
            {store.running ? (
              <><Loader2 size={16} className="animate-spin" /> Running...</>
            ) : (
              <><Zap size={16} /> Run Test Suite</>
            )}
          </Button>
          {store.currentSuite && (
            <span className="text-sm text-ink-muted">
              {store.currentSuite.scenarios.length} scenario(s) · {store.currentSuite.evaluators.length} evaluator(s)
            </span>
          )}
        </div>
        {isCharged && (
          <p id="run-cost-note" className="text-sm text-ink">
            Tests make real images and videos, and each one is charged.
          </p>
        )}
      </div>

      {store.running && store.runProgress && store.runProgress.total > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-ink-muted">
            <span>{store.runProgress.completed}/{store.runProgress.total} scenarios</span>
            <span>{progressPct}%</span>
          </div>
          <div className="w-full bg-surface-sunken rounded-full h-2">
            <div
              className="bg-accent h-2 rounded-full transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>
          {store.runProgress.currentScenario && (
            <p className="text-xs text-ink-subtle truncate">
              Current: {store.runProgress.currentScenario}
            </p>
          )}
        </div>
      )}

      {/* Live Activity Log */}
      {store.liveLog.length > 0 && (
        <section>
          <h4 className="text-sm font-semibold text-ink mb-2 flex items-center gap-2">
            <Activity size={14} /> Live Activity
          </h4>
          <div className="bg-canvas border border-line rounded-lg p-3 max-h-64 overflow-y-auto font-mono text-xs space-y-1">
            {store.liveLog.map((entry, idx) => (
              <div key={idx} className="flex gap-2">
                <span className="text-ink-subtle shrink-0">{entry.timestamp}</span>
                <span className={
                  entry.type === 'error' ? 'text-danger' :
                  entry.type === 'result' ? (entry.message.includes('PASSED') ? 'text-success' : 'text-danger') :
                  entry.type === 'analysis' ? 'text-warning' :
                  entry.type === 'progress' ? 'text-info' :
                  'text-ink-muted'
                }>
                  {entry.type === 'result' && (entry.message.includes('PASSED') ? '  ' : '  ')}
                  {entry.type === 'error' && '  '}
                  {entry.type === 'analysis' && '  '}
                  {entry.type === 'progress' && '  '}
                  {entry.type === 'info' && '  '}
                  {entry.message}
                </span>
              </div>
            ))}
            <div ref={logEndRef} />
          </div>
        </section>
      )}

      {/* Final results display */}
      {store.currentRun && store.currentRun.status === 'completed' && (
        <RunResultsDisplay run={store.currentRun} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Scorecard Tab
// ---------------------------------------------------------------------------

function ScorecardTab() {
  const store = useSimulatorV2Store();
  const canBuild = useCanBuild();

  if (!store.currentRun) {
    return (
      <div className="text-ink-muted text-sm py-8">
        No run is open. {canBuild ? 'Run a test suite' : 'Choose a run in the history'} to see the scorecard.
      </div>
    );
  }

  const run = store.currentRun;
  const score = run.health_score ?? run.overall_score ?? 0;
  const color = score >= 80 ? 'green' : score >= 50 ? 'yellow' : 'red';

  return (
    <div className="space-y-6">
      {/* Health Score Donut */}
      <div className="flex items-center gap-6">
        <div className={`w-28 h-28 rounded-full flex items-center justify-center text-3xl font-semibold border-4 border-${color}-500 text-${color}-400 bg-${color}-900/20`}>
          {score.toFixed(0)}%
        </div>
        <div>
          <p className="text-lg font-semibold text-ink">
            Health Score
          </p>
          <p className="text-sm text-ink-muted">
            {run.passed} of {run.total_scenarios} scenarios passed
          </p>
          <p className="text-xs text-ink-subtle mt-1">
            Avg latency: {run.summary.avg_latency_s?.toFixed(1)}s · 
            Total tool calls: {run.summary.total_tool_calls}
          </p>
        </div>
      </div>

      {/* Evaluator Matrix */}
      {run.results.length > 0 && run.results[0]?.eval_results && (
        <section>
          <h3 className="text-lg font-semibold text-ink mb-3">Evaluator Matrix</h3>
          <div className="overflow-x-auto">
            <table className="table-cards w-full text-sm">
              <thead>
                <tr className="text-ink-subtle border-b border-line">
                  <th className="text-left py-2 px-3">Evaluator</th>
                  {run.results.map((_, idx) => (
                    <th key={idx} className="text-center py-2 px-2">S{idx + 1}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {run.results[0]?.eval_results?.results?.map((evalItem: any, evalIdx: number) => (
                  <tr key={evalIdx} className="border-b border-line">
                    <td className="py-2 px-3 text-ink-muted font-mono text-xs">
                      {evalItem.name}
                    </td>
                    {run.results.map((scenario, sIdx) => {
                      const sEval = scenario.eval_results?.results?.[evalIdx];
                      return (
                        <td key={sIdx} className="text-center py-2 px-2">
                          {sEval?.passed ? (
                            <CheckCircle2 size={14} className="text-success inline" />
                          ) : (
                            <XCircle size={14} className="text-danger inline" />
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Per-scenario breakdown */}
      <section>
        <h3 className="text-lg font-semibold text-ink mb-3">Scenario Breakdown</h3>
        <div className="space-y-3">
          {run.results.map((r, idx) => (
            <ScenarioResultCard key={idx} result={r} index={idx} />
          ))}
        </div>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Analysis Tab
// ---------------------------------------------------------------------------

function AnalysisTab() {
  const store = useSimulatorV2Store();
  const addToast = useUIStore((s) => s.addToast);

  const handleAnalyze = async () => {
    await store.runStaticAnalysis();
    addToast('Static analysis complete', 'success');
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-4">
        <Button onClick={handleAnalyze} disabled={store.analyzingStatic}>
          {store.analyzingStatic ? (
            <><Loader2 size={16} className="animate-spin" /> Analyzing...</>
          ) : (
            <><Shield size={16} /> Run Static Analysis</>
          )}
        </Button>
      </div>

      {store.staticAnalysis && (
        <div className="space-y-4">
          <div className="flex items-center gap-4">
            <div className={`px-4 py-2 rounded-lg ${store.staticAnalysis.passed ? 'bg-success-soft border border-success/40' : 'bg-danger-soft border border-danger/40'}`}>
              <span className={`text-sm font-medium ${store.staticAnalysis.passed ? 'text-success' : 'text-danger'}`}>
                {store.staticAnalysis.passed ? 'PASSED' : 'ISSUES FOUND'}
              </span>
            </div>
            <div className="flex gap-3 text-xs text-ink-muted">
              {store.staticAnalysis.error_count > 0 && (
                <span className="text-danger">{store.staticAnalysis.error_count} error(s)</span>
              )}
              {store.staticAnalysis.warning_count > 0 && (
                <span className="text-warning">{store.staticAnalysis.warning_count} warning(s)</span>
              )}
              {store.staticAnalysis.info_count > 0 && (
                <span className="text-info">{store.staticAnalysis.info_count} info</span>
              )}
            </div>
          </div>

          <div className="space-y-2">
            {store.staticAnalysis.issues.map((issue, idx) => (
              <div
                key={idx}
                className={`flex items-start gap-3 p-3 rounded-lg border ${
                  issue.severity === 'error' ? 'border-danger/40 bg-danger-soft' :
                  issue.severity === 'warning' ? 'border-warning/40 bg-warning-soft' :
                  'border-info/40 bg-info-soft'
                }`}
              >
                {issue.severity === 'error' ? <XCircle size={16} className="text-danger mt-0.5 shrink-0" /> :
                 issue.severity === 'warning' ? <AlertTriangle size={16} className="text-warning mt-0.5 shrink-0" /> :
                 <Info size={16} className="text-info mt-0.5 shrink-0" />}
                <div>
                  <p className="text-sm text-ink">{issue.message}</p>
                  <p className="text-xs text-ink-subtle mt-0.5">
                    {issue.category}{issue.node_name && ` · ${issue.node_name}`}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// History Tab
// ---------------------------------------------------------------------------

function HistoryTab() {
  const store = useSimulatorV2Store();
  const canBuild = useCanBuild();

  useEffect(() => {
    store.fetchRuns();
  }, []);

  return (
    <div className="space-y-4">
      <h3 className="text-lg font-semibold text-ink">Run History</h3>
      {store.loading ? (
        <div className="flex items-center text-ink-muted py-8">
          <Loader2 size={16} className="animate-spin mr-2" /> Loading...
        </div>
      ) : store.runs.length === 0 ? (
        <p className="text-ink-muted text-sm">No runs yet.</p>
      ) : (
        <div className="space-y-2">
          {store.runs.map((run) => (
            <div
              key={run.id}
              className="flex items-center justify-between bg-surface-sunken/60 rounded-lg border border-line p-3 cursor-pointer hover:bg-surface-sunken/60"
              onClick={() => store.fetchRun(run.id)}
            >
              <div className="flex items-center gap-3">
                {run.is_baseline && <Target size={14} className="text-warning" />}
                <div>
                  <p className="text-sm text-ink">
                    {run.run_label || run.created_at || run.id.slice(0, 8)}
                  </p>
                  <p className="text-xs text-ink-subtle">
                    Score:{' '}
                    <span className={(run.overall_score ?? 0) >= 70 ? 'text-success' : 'text-danger'}>
                      {run.overall_score?.toFixed(1) ?? '-'}%
                    </span>
                    {' · '}{run.passed}/{run.total_scenarios} passed
                    {' · '}{run.status}
                  </p>
                </div>
              </div>
              {canBuild && (
                <div className="flex gap-2">
                  {!run.is_baseline && run.status === 'completed' && (
                    <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); store.setBaseline(run.id); }}>
                      <Target size={12} /> Baseline
                    </Button>
                  )}
                  <Button size="sm" variant="ghost" onClick={(e) => {
                      e.stopPropagation();
                      store.exportToPhoenix(run.id).then((project) => {
                        if (project) {
                          const phoenixBase = import.meta.env.VITE_PHOENIX_URL || 'http://127.0.0.1:6006';
                          window.open(`${phoenixBase}/projects`, '_blank');
                        }
                      });
                    }}>
                    <ExternalLink size={12} /> Phoenix
                  </Button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Shared result components
// ---------------------------------------------------------------------------

function RunResultsDisplay({ run }: { run: any }) {
  const score = run.health_score ?? run.overall_score ?? 0;
  const color = score >= 80 ? 'green' : score >= 50 ? 'yellow' : 'red';

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4">
        <div className={`w-16 h-16 rounded-full flex items-center justify-center text-xl font-semibold border-3 border-${color}-500 text-${color}-400 bg-${color}-900/20`}>
          {score.toFixed(0)}%
        </div>
        <div>
          <p className="text-sm text-ink">{run.passed}/{run.total_scenarios} passed</p>
          <p className="text-xs text-ink-subtle">
            Avg latency: {run.summary?.avg_latency_s?.toFixed(1)}s
          </p>
        </div>
      </div>

      <div className="space-y-2">
        {run.results?.map((r: any, idx: number) => (
          <ScenarioResultCard key={idx} result={r} index={idx} />
        ))}
      </div>
    </div>
  );
}

function ScenarioResultCard({ result, index }: { result: any; index: number }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="bg-surface-sunken/60 rounded-lg border border-line p-4">
      <div className="flex items-center justify-between mb-1">
        <div className="flex items-center gap-2">
          {result.passed ? (
            <CheckCircle2 size={16} className="text-success" />
          ) : (
            <XCircle size={16} className="text-danger" />
          )}
          <p className="text-sm font-medium text-ink truncate max-w-md">
            #{index + 1}: {result.input_message}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span className={`text-xs font-medium ${result.passed ? 'text-success' : 'text-danger'}`}>
            {((result.eval_score ?? result.score ?? 0) * 100).toFixed(0)}%
          </span>
          <span className="text-xs text-ink-subtle">
            {result.latency_s?.toFixed(1)}s
          </span>
          {result.tool_sequence?.length > 0 && (
            <span className="text-xs text-ink-subtle">
              {result.tool_sequence.length} tools
            </span>
          )}
          <button className="text-ink-muted hover:text-ink" onClick={() => setExpanded((v) => !v)}>
            {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="mt-3 space-y-3">
          {/* Tool Trace Timeline */}
          {result.tool_sequence?.length > 0 && (
            <div>
              <p className="text-xs font-medium text-ink-subtle mb-1">Tool Call Sequence</p>
              <div className="flex flex-wrap gap-1">
                {result.tool_sequence.map((tool: string, i: number) => (
                  <span key={i} className="text-xs bg-surface-sunken/60 text-ink-muted px-2 py-0.5 rounded font-mono">
                    {i + 1}. {tool}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Output comparison */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            {result.expected_output && (
              <div>
                <p className="text-xs font-medium text-ink-subtle mb-1">Expected</p>
                <p className="text-sm text-ink-muted bg-canvas rounded p-3 whitespace-pre-wrap max-h-40 overflow-y-auto">
                  {result.expected_output}
                </p>
              </div>
            )}
            <div>
              <p className="text-xs font-medium text-ink-subtle mb-1">Actual</p>
              <p className="text-sm text-ink-muted bg-canvas rounded p-3 whitespace-pre-wrap max-h-40 overflow-y-auto">
                {result.actual_output}
              </p>
            </div>
          </div>

          {/* Eval results */}
          {result.eval_results?.results?.length > 0 && (
            <div>
              <p className="text-xs font-medium text-ink-subtle mb-1">Evaluator Results</p>
              <div className="space-y-1">
                {result.eval_results.results.map((e: any, i: number) => (
                  <div key={i} className="flex items-center gap-2 text-xs">
                    {e.passed ? <CheckCircle2 size={12} className="text-success" /> : <XCircle size={12} className="text-danger" />}
                    <span className="text-ink-muted">{e.name}</span>
                    <span className="text-ink-subtle ml-auto">{e.explanation}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
