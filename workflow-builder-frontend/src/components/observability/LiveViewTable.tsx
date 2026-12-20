import { useEffect, useState } from 'react';
import { Loader2, Square } from 'lucide-react';
import type { LiveRunItem, LiveRunStatus } from '../../types/observability';

interface Props {
  runs: LiveRunItem[];
  loading: boolean;
  stoppingIds?: Set<string>;
  /** Without it the runs are only shown. */
  onForceStop?: (threadId: string) => void;
}

const STATUS_CONFIG: Record<LiveRunStatus, { label: string; className: string }> = {
  running: {
    label: 'Running',
    className: 'bg-spotify-green/20 text-spotify-green',
  },
  to_be_approved: {
    label: 'To be approved',
    className: 'bg-yellow-500/20 text-yellow-400',
  },
  interrupted: {
    label: 'Interrupted',
    className: 'bg-orange-500/20 text-orange-400',
  },
  error: {
    label: 'Error',
    className: 'bg-spotify-red/20 text-spotify-red',
  },
};

export function formatElapsed(startedAt: string | null): string {
  if (!startedAt) return '—';
  const ms = Date.now() - new Date(startedAt).getTime();
  if (ms < 0) return '0s';
  const totalSeconds = Math.floor(ms / 1000);
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}

function formatDateTime(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function StatusBadge({ status }: { status: LiveRunStatus }) {
  const cfg = STATUS_CONFIG[status] ?? STATUS_CONFIG.running;
  return (
    <span className={`text-xs font-medium px-2 py-0.5 rounded-full ${cfg.className}`}>
      {cfg.label}
    </span>
  );
}

function ElapsedCell({ startedAt }: { startedAt: string | null }) {
  const [elapsed, setElapsed] = useState(() => formatElapsed(startedAt));

  useEffect(() => {
    if (!startedAt) return;
    setElapsed(formatElapsed(startedAt));
    const id = setInterval(() => setElapsed(formatElapsed(startedAt)), 1000);
    return () => clearInterval(id);
  }, [startedAt]);

  return <>{elapsed}</>;
}

export default function LiveViewTable({ runs, loading, stoppingIds, onForceStop }: Props) {
  return (
    <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider">
          Live Workflow Runs
        </h3>
        {runs.length > 0 && (
          <span className="text-[10px] text-spotify-lightgray">
            {runs.length} active
          </span>
        )}
      </div>

      {loading && runs.length === 0 && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="animate-spin text-spotify-green" size={20} />
        </div>
      )}

      {!loading && runs.length === 0 && (
        <p className="text-spotify-silver text-sm text-center py-6">
          No workflows currently running
        </p>
      )}

      {runs.length > 0 && (
        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
                <th className="py-2 px-4">Workflow Name</th>
                <th className="py-2 px-4">DateTime Started</th>
                <th className="py-2 px-4">Running For</th>
                <th className="py-2 px-4">Current Step</th>
                <th className="py-2 px-4">Status</th>
                {/* Stays in sight when the table scrolls sideways. */}
                {onForceStop && <th className="sticky right-0 bg-spotify-darkgray py-2 px-4">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => {
                const isStopping = stoppingIds?.has(run.thread_id) ?? false;
                return (
                  <tr
                    key={run.thread_id}
                    className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors"
                  >
                    <td className="py-3 px-4 max-w-[18rem]">
                      <span className="text-spotify-white font-medium [overflow-wrap:anywhere]">
                        {run.workflow_name || 'Unknown workflow'}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {formatDateTime(run.started_at)}
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      <ElapsedCell startedAt={run.started_at} />
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {run.current_step || '—'}
                    </td>
                    <td className="py-3 px-4">
                      <StatusBadge status={run.status} />
                      {run.reason === 'step_limit' && (
                        <p className="mt-1 text-xs text-spotify-silver">Stopped at its step limit</p>
                      )}
                    </td>
                    {onForceStop && (
                      <td className="sticky right-0 bg-spotify-darkgray py-3 px-4">
                        <button
                          onClick={() => onForceStop(run.thread_id)}
                          disabled={isStopping}
                          title="Force stop this workflow run"
                          aria-label={`${isStopping ? 'Stopping' : 'Stop'} ${run.workflow_name || 'this run'}`}
                          className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded
                            bg-spotify-red/15 text-spotify-red hover:bg-spotify-red/30
                            disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                        >
                          {isStopping ? (
                            <Loader2 className="animate-spin" size={12} />
                          ) : (
                            <Square size={12} />
                          )}
                          {isStopping ? 'Stopping…' : 'Stop'}
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
