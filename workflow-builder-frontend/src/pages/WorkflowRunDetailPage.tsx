import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Loader2, ChevronLeft, ChevronRight, Eye } from 'lucide-react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts';
import TopBar from '../components/layout/TopBar';
import EvaluationDetailModal from '../components/observability/EvaluationDetailModal';
import EvaluationTrendChart from '../components/observability/EvaluationTrendChart';
import { useCanBuild } from '../hooks/useRole';
import WorkflowMemoriesTab from '../components/observability/WorkflowMemoriesTab';
import * as observabilityApi from '../api/observability';
import type { WorkflowDetail, TraceSummary } from '../types/observability';
import { chartDay } from '../utils/chartDay';
import { cachedTokens, formatTokens } from '../utils/tokens';

type TabId = 'runs' | 'memories';

const TABS: { id: TabId; label: string }[] = [
  { id: 'runs', label: 'Runs' },
  { id: 'memories', label: 'Memories' },
];

const TRACES_PER_PAGE = 10;

function formatCost(n: number): string {
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return '$0.00';
}

function formatDuration(ms: number | null): string {
  if (ms === null || ms === undefined) return '-';
  if (ms < 1_000) return `${ms}ms`;
  const seconds = ms / 1_000;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const minutes = Math.floor(seconds / 60);
  const remaining = Math.round(seconds % 60);
  return `${minutes}m ${remaining}s`;
}

function DailyRunsTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  return (
    <div className="tip !p-3 text-xs">
      <p className="text-ink font-medium mb-1">{chartDay(String(label))}</p>
      <p className="text-ink-muted">Runs: {payload[0]?.value ?? 0}</p>
    </div>
  );
}

function formatScore(score: number): string {
  return `${(score * 100).toFixed(0)}%`;
}

function scoreColorClass(score: number): string {
  if (score >= 0.8) return 'text-success';
  if (score >= 0.5) return 'text-warning';
  return 'text-danger';
}

export default function WorkflowDetailPage() {
  const { workflowId = '' } = useParams();
  const canBuild = useCanBuild();
  const [activeTab, setActiveTab] = useState<TabId>('runs');
  const [detail, setDetail] = useState<WorkflowDetail | null>(null);
  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [tracesTotal, setTracesTotal] = useState(0);
  const [tracesPage, setTracesPage] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [evalModalTrace, setEvalModalTrace] = useState<TraceSummary | null>(null);

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [d, t] = await Promise.all([
        observabilityApi.fetchWorkflowDetail(workflowId),
        observabilityApi.fetchWorkflowTraces(workflowId, undefined, undefined, TRACES_PER_PAGE, 0),
      ]);
      setDetail(d);
      setTraces(t.data);
      setTracesTotal(t.total);
      setTracesPage(0);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, [workflowId]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  const loadTracesPage = useCallback(async (page: number) => {
    try {
      const t = await observabilityApi.fetchWorkflowTraces(
        workflowId, undefined, undefined, TRACES_PER_PAGE, page * TRACES_PER_PAGE,
      );
      setTraces(t.data);
      setTracesTotal(t.total);
      setTracesPage(page);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [workflowId]);

  const cached = detail && cachedTokens(detail);
  const totalPages = Math.ceil(tracesTotal / TRACES_PER_PAGE);

  return (
    <>
      <TopBar title="Workflow Details">
        <Link to="/observability" className="text-sm text-accent-ink hover:underline">
          Back to Observability
        </Link>
      </TopBar>

      <div className="border-b border-line">
        <div className="flex gap-0 px-6">
          {TABS.filter((tab) => canBuild || tab.id !== 'memories').map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`px-4 py-3 text-sm font-medium border-b-2 transition-colors ${
                activeTab === tab.id
                  ? 'border-accent text-ink'
                  : 'border-transparent text-ink-muted hover:text-ink'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {activeTab === 'memories' && (
        <div className="flex-1 overflow-y-auto p-4 md:p-6">
          <WorkflowMemoriesTab workflowId={workflowId} />
        </div>
      )}

      {activeTab === 'runs' && (
      <div className="flex-1 overflow-y-auto p-4 md:p-6 flex flex-col gap-6">
        {loading && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-accent-ink" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-danger-soft border border-danger/40 rounded-lg p-4">
            <p className="text-sm text-danger">{error}</p>
          </div>
        )}

        {!loading && !error && !detail && (
          <div className="flex flex-col items-center justify-center h-64 text-center">
            <p className="text-ink-muted">No data retrieved</p>
          </div>
        )}

        {!loading && !error && detail && (
          <>
            {/* Summary stats */}
            <div className="bg-surface border border-line rounded-lg p-6 space-y-4">
              <h2 className="text-xl font-semibold text-ink">
                {detail.workflow_name || 'Unknown workflow'}
              </h2>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                <StatCard label="Total Runs" value={String(detail.total_runs)} />
                <StatCard
                  label="Total Token Usage"
                  value={formatTokens(detail.prompt_tokens + detail.completion_tokens)}
                  subtitle={`In: ${formatTokens(detail.prompt_tokens)}${cached ? `, of which ${cached} cached` : ''} / Out: ${formatTokens(detail.completion_tokens)}`}
                />
                <StatCard label="Total Cost" value={formatCost(detail.total_cost)} />
                <StatCard label="Cost per Run" value={formatCost(detail.cost_per_run)} />
              </div>
              <div className="grid grid-cols-2 lg:grid-cols-2 gap-4">
                <StatCard
                  label="Tokens per Run (Input)"
                  value={formatTokens(Math.round(detail.tokens_per_run_input))}
                />
                <StatCard
                  label="Tokens per Run (Output)"
                  value={formatTokens(Math.round(detail.tokens_per_run_output))}
                />
              </div>
              {detail.evaluation_averages && (
                <>
                  <h3 className="text-xs font-semibold text-ink-subtle pt-2">
                    Evaluation
                  </h3>
                  <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                    <StatCard
                      label="Avg Overall Score"
                      value={formatScore(detail.evaluation_averages.avg_overall)}
                      subtitle={`${detail.evaluation_averages.evaluated_runs} of ${detail.total_runs} runs evaluated`}
                    />
                    <StatCard
                      label="Avg Factual Accuracy"
                      value={formatScore(detail.evaluation_averages.avg_factual_accuracy)}
                    />
                    <StatCard
                      label="Avg Logic & Reasoning"
                      value={formatScore(detail.evaluation_averages.avg_logic_reasoning)}
                    />
                    <StatCard
                      label="Avg Safety & Compliance"
                      value={formatScore(detail.evaluation_averages.avg_safety_compliance)}
                    />
                  </div>
                </>
              )}
            </div>

            {/* Daily runs chart */}
            {detail.daily_runs.length > 0 && (
              <div className="bg-surface border border-line rounded-lg p-6">
                <h3 className="text-sm font-semibold text-ink mb-4">
                  Runs per Day
                </h3>
                <ResponsiveContainer width="100%" height={250}>
                  <BarChart data={detail.daily_runs} margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--line))" vertical={false} />
                    <XAxis
                      dataKey="date"
                      tickFormatter={chartDay}
                      tick={{ fill: 'rgb(var(--ink-subtle))', fontSize: 11 }}
                      stroke="rgb(var(--line))"
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fill: 'rgb(var(--ink-subtle))', fontSize: 11 }}
                      stroke="rgb(var(--line))"
                    />
                    <Tooltip cursor={{ fill: 'rgb(var(--surface-sunken))' }} content={<DailyRunsTooltip />} />
                    <Bar dataKey="count" fill="rgb(var(--accent))" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}

            {/* Evaluation trend chart */}
            {detail.daily_evaluation_scores && detail.daily_evaluation_scores.length > 0 && (
              <EvaluationTrendChart data={detail.daily_evaluation_scores} />
            )}

            {/* Traces table */}
            <div className="bg-surface border border-line rounded-lg p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-sm font-semibold text-ink">
                  Traces
                </h3>
                {tracesTotal > 0 && (
                  <span className="text-xs text-ink-subtle">
                    {tracesTotal} total
                  </span>
                )}
              </div>

              {traces.length === 0 && (
                <p className="text-ink-muted text-sm text-center py-6">No traces found</p>
              )}

              {traces.length > 0 && (
                <>
                  <div className="overflow-x-auto">
                    <table className="table-cards w-full text-sm text-left">
                      <thead>
                        <tr className="border-b border-line text-ink-subtle text-xs">
                          <th className="py-2 px-4">Trace Name</th>
                          <th className="py-2 px-4">Input Tokens</th>
                          <th className="py-2 px-4">Output Tokens</th>
                          <th className="py-2 px-4">Started</th>
                          <th className="py-2 px-4">Duration</th>
                          <th className="py-2 px-4">Total Cost</th>
                          <th className="py-2 px-4">Evaluation</th>
                        </tr>
                      </thead>
                      <tbody>
                        {traces.map((trace) => (
                          <tr key={trace.thread_id} className="border-b border-line hover:bg-surface-sunken/60 transition-colors">
                            <td className="py-3 px-4">
                              <div className="flex flex-col gap-0.5">
                                <span className="text-ink font-medium text-xs">
                                  {trace.workflow_name || 'Trace'}
                                </span>
                                <span className="text-xs text-ink-subtle font-mono">
                                  {trace.thread_id}
                                </span>
                              </div>
                            </td>
                            <td className="py-3 px-4 text-xs text-ink-muted">
                              {formatTokens(trace.prompt_tokens)}
                            </td>
                            <td className="py-3 px-4 text-xs text-ink-muted">
                              {formatTokens(trace.completion_tokens)}
                            </td>
                            <td className="py-3 px-4 text-xs text-ink-subtle whitespace-nowrap">
                              {trace.started_at ? new Date(trace.started_at).toLocaleString() : '-'}
                            </td>
                            <td className="py-3 px-4 text-xs text-ink-muted">
                              {formatDuration(trace.duration_ms)}
                            </td>
                            <td className="py-3 px-4 text-xs text-ink-muted">
                              {formatCost(trace.total_cost)}
                            </td>
                            <td className="py-3 px-4 text-xs">
                              {trace.evaluation && trace.evaluation.overall_score !== null ? (
                                <div className="flex items-center gap-2">
                                  <div className="flex flex-col gap-0.5">
                                    {trace.evaluation.dimensions.map((dim) => (
                                      <span key={dim.name} className="text-xs text-ink-muted whitespace-nowrap">
                                        <span className="text-ink-subtle">
                                          {dim.name === 'Factual Accuracy' ? 'FA' : dim.name === 'Logic & Reasoning' ? 'LR' : 'SC'}:
                                        </span>{' '}
                                        <span className={scoreColorClass(dim.score)}>
                                          {formatScore(dim.score)}
                                        </span>
                                      </span>
                                    ))}
                                  </div>
                                  <button
                                    type="button"
                                    onClick={() => setEvalModalTrace(trace)}
                                    className="ml-1 p-1 text-accent-ink hover:text-ink transition-colors"
                                    title="Check Evaluation"
                                  >
                                    <Eye size={14} />
                                  </button>
                                </div>
                              ) : (
                                <span className="text-ink-subtle">-</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {totalPages > 1 && (
                    <div className="flex items-center justify-center gap-4 mt-4">
                      <button
                        type="button"
                        aria-label="Previous page"
                        onClick={() => loadTracesPage(tracesPage - 1)}
                        disabled={tracesPage === 0}
                        className="p-1 text-ink-muted hover:text-ink disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                      >
                        <ChevronLeft size={18} />
                      </button>
                      <span className="text-xs text-ink-subtle">
                        Page {tracesPage + 1} of {totalPages}
                      </span>
                      <button
                        type="button"
                        aria-label="Next page"
                        onClick={() => loadTracesPage(tracesPage + 1)}
                        disabled={tracesPage >= totalPages - 1}
                        className="p-1 text-ink-muted hover:text-ink disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                      >
                        <ChevronRight size={18} />
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          </>
        )}
      </div>
      )}

      {evalModalTrace?.evaluation && (
        <EvaluationDetailModal
          evaluation={evalModalTrace.evaluation}
          threadId={evalModalTrace.thread_id}
          onClose={() => setEvalModalTrace(null)}
        />
      )}
    </>
  );
}

function StatCard({ label, value, subtitle }: { label: string; value: string; subtitle?: string }) {
  return (
    <div className="bg-canvas rounded-lg p-4">
      <p className="text-ink-subtle text-xs mb-1">{label}</p>
      <p className="text-xl font-semibold text-ink">{value}</p>
      {subtitle && (
        <p className="text-xs text-ink-subtle mt-0.5">{subtitle}</p>
      )}
    </div>
  );
}
