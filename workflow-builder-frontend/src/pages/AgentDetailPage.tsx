import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Loader2, ChevronLeft, ChevronRight } from 'lucide-react';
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
import * as observabilityApi from '../api/observability';
import type { AgentDetail, AgentTraceSummary } from '../types/observability';
import { chartDay } from '../utils/chartDay';

const TRACES_PER_PAGE = 10;

function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return n.toLocaleString();
}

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
    <div className="bg-[#282828] border border-[#404040] rounded-lg p-3 text-xs">
      <p className="text-white font-medium mb-1">{chartDay(String(label))}</p>
      <p className="text-[#b3b3b3]">Runs: {payload[0]?.value ?? 0}</p>
    </div>
  );
}

function ContextBar({ percent }: { percent: number }) {
  const color =
    percent >= 90 ? 'bg-red-500' : percent >= 70 ? 'bg-yellow-500' : 'bg-spotify-green';
  return (
    <div className="w-16 h-1.5 bg-spotify-gray rounded-full overflow-hidden">
      <div
        className={`h-full rounded-full ${color}`}
        style={{ width: `${Math.min(percent, 100)}%` }}
      />
    </div>
  );
}

export default function AgentDetailPage() {
  const { agentName = '' } = useParams();
  const decodedName = decodeURIComponent(agentName);
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [traces, setTraces] = useState<AgentTraceSummary[]>([]);
  const [tracesTotal, setTracesTotal] = useState(0);
  const [tracesPage, setTracesPage] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDetail = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [d, t] = await Promise.all([
        observabilityApi.fetchAgentDetail(decodedName),
        observabilityApi.fetchAgentTraces(decodedName, undefined, undefined, TRACES_PER_PAGE, 0),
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
  }, [decodedName]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  const loadTracesPage = useCallback(async (page: number) => {
    try {
      const t = await observabilityApi.fetchAgentTraces(
        decodedName, undefined, undefined, TRACES_PER_PAGE, page * TRACES_PER_PAGE,
      );
      setTraces(t.data);
      setTracesTotal(t.total);
      setTracesPage(page);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [decodedName]);

  const totalPages = Math.ceil(tracesTotal / TRACES_PER_PAGE);

  return (
    <>
      <TopBar title="Agent Details">
        <Link to="/observability" className="text-sm text-spotify-green hover:underline">
          Back to Observability
        </Link>
      </TopBar>

      <div className="flex-1 overflow-y-auto p-4 md:p-6 flex flex-col gap-6">
        {loading && (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="animate-spin text-spotify-green" size={32} />
          </div>
        )}

        {error && (
          <div className="bg-spotify-red/10 border border-spotify-red/30 rounded-lg p-4">
            <p className="text-sm text-spotify-red">{error}</p>
          </div>
        )}

        {!loading && !error && !detail && (
          <div className="flex flex-col items-center justify-center h-64 text-center">
            <p className="text-spotify-silver">No data retrieved</p>
          </div>
        )}

        {!loading && !error && detail && (
          <>
            {/* Summary stats */}
            <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6 space-y-4">
              <h2 className="text-xl font-bold text-spotify-white">
                {detail.agent_name || 'Unknown agent'}
              </h2>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                <StatCard label="Total Runs" value={String(detail.total_runs)} />
                <StatCard
                  label="Total Token Usage"
                  value={formatTokens(detail.prompt_tokens + detail.completion_tokens)}
                  subtitle={`In: ${formatTokens(detail.prompt_tokens)} / Out: ${formatTokens(detail.completion_tokens)}`}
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
            </div>

            {/* Daily runs chart */}
            {detail.daily_runs.length > 0 && (
              <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
                <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider mb-4">
                  Runs per Day
                </h3>
                <ResponsiveContainer width="100%" height={250}>
                  <BarChart data={detail.daily_runs} margin={{ top: 5, right: 20, bottom: 5, left: 10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#333" vertical={false} />
                    <XAxis
                      dataKey="date"
                      tickFormatter={chartDay}
                      tick={{ fill: '#a7a7a7', fontSize: 11 }}
                      stroke="#333"
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fill: '#a7a7a7', fontSize: 11 }}
                      stroke="#333"
                    />
                    <Tooltip content={<DailyRunsTooltip />} />
                    <Bar dataKey="count" fill="#1DB954" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}

            {/* Traces table */}
            <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider">
                  Traces
                </h3>
                {tracesTotal > 0 && (
                  <span className="text-[10px] text-spotify-lightgray">
                    {tracesTotal} total
                  </span>
                )}
              </div>

              {traces.length === 0 && (
                <p className="text-spotify-silver text-sm text-center py-6">No traces found</p>
              )}

              {traces.length > 0 && (
                <>
                  <div className="overflow-x-auto">
                    <table className="table-cards w-full text-sm text-left">
                      <thead>
                        <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
                          <th className="py-2 px-4">Trace Name</th>
                          <th className="py-2 px-4">Input Tokens</th>
                          <th className="py-2 px-4">Output Tokens</th>
                          <th className="py-2 px-4">Context Used</th>
                          <th className="py-2 px-4">Started</th>
                          <th className="py-2 px-4">Duration</th>
                          <th className="py-2 px-4">Total Cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {traces.map((trace) => (
                          <tr key={trace.thread_id} className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors">
                            <td className="py-3 px-4">
                              <div className="flex flex-col gap-0.5">
                                <span className="text-spotify-white font-medium text-xs">
                                  {trace.workflow_name || 'Trace'}
                                </span>
                                <span className="text-[10px] text-spotify-lightgray font-mono">
                                  {trace.thread_id}
                                </span>
                              </div>
                            </td>
                            <td className="py-3 px-4 text-xs text-spotify-silver">
                              {formatTokens(trace.prompt_tokens)}
                            </td>
                            <td className="py-3 px-4 text-xs text-spotify-silver">
                              {formatTokens(trace.completion_tokens)}
                            </td>
                            <td className="py-3 px-4">
                              <div className="flex flex-col gap-1">
                                <span className="text-xs text-spotify-silver whitespace-nowrap">
                                  {formatTokens(trace.context_used_tokens)}
                                  {trace.context_window_size != null && (
                                    <span className="text-spotify-lightgray">
                                      {' / '}{formatTokens(trace.context_window_size)}
                                    </span>
                                  )}
                                </span>
                                {trace.context_used_percent != null ? (
                                  <div className="flex items-center gap-1.5">
                                    <ContextBar percent={trace.context_used_percent} />
                                    <span className="text-[10px] text-spotify-lightgray">
                                      {trace.context_used_percent.toFixed(1)}%
                                    </span>
                                  </div>
                                ) : (
                                  <span className="text-[10px] text-spotify-lightgray">-</span>
                                )}
                              </div>
                            </td>
                            <td className="py-3 px-4 text-xs text-spotify-lightgray whitespace-nowrap">
                              {trace.started_at ? new Date(trace.started_at).toLocaleString() : '-'}
                            </td>
                            <td className="py-3 px-4 text-xs text-spotify-silver">
                              {formatDuration(trace.duration_ms)}
                            </td>
                            <td className="py-3 px-4 text-xs text-spotify-silver">
                              {formatCost(trace.total_cost)}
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
                        className="p-1 text-spotify-silver hover:text-spotify-white disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                      >
                        <ChevronLeft size={18} />
                      </button>
                      <span className="text-xs text-spotify-lightgray">
                        Page {tracesPage + 1} of {totalPages}
                      </span>
                      <button
                        type="button"
                        aria-label="Next page"
                        onClick={() => loadTracesPage(tracesPage + 1)}
                        disabled={tracesPage >= totalPages - 1}
                        className="p-1 text-spotify-silver hover:text-spotify-white disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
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
    </>
  );
}

function StatCard({ label, value, subtitle }: { label: string; value: string; subtitle?: string }) {
  return (
    <div className="bg-spotify-black/30 rounded-lg p-4">
      <p className="text-spotify-lightgray text-xs uppercase tracking-wider mb-1">{label}</p>
      <p className="text-xl font-bold text-spotify-white">{value}</p>
      {subtitle && (
        <p className="text-[10px] text-spotify-lightgray mt-0.5">{subtitle}</p>
      )}
    </div>
  );
}
