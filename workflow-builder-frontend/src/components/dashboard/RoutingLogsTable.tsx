import { useEffect, useState } from 'react';
import { useChannelStore } from '../../stores/channelStore';
import { Hash, Send, Loader2 } from 'lucide-react';
import type { RoutingLog } from '../../types/channel';
import Modal from '../shared/Modal';

const CHANNEL_ICONS: Record<string, React.ReactNode> = {
  telegram: <Send size={12} />,
  slack: <Hash size={12} />,
};

const CHANNEL_ICONS_LG: Record<string, React.ReactNode> = {
  telegram: <Send size={16} />,
  slack: <Hash size={16} />,
};

function StatusBadge({ status }: { status: string }) {
  const color =
    status === 'success'
      ? 'bg-green-500/15 text-green-400'
      : 'bg-red-500/15 text-red-400';
  return (
    <span className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${color}`}>
      {status}
    </span>
  );
}

function LogDetailModal({
  log,
  onClose,
}: {
  log: RoutingLog | null;
  onClose: () => void;
}) {
  if (!log) return null;

  const time = new Date(log.created_at).toLocaleString();
  const hasSenderInfo =
    log.sender_info && Object.keys(log.sender_info).length > 0;

  return (
    <Modal open={!!log} onClose={onClose} title="Routing Log Details" wide>
      <div className="space-y-5">
        <div className="flex items-center gap-6 text-xs text-spotify-silver">
          <span className="flex items-center gap-1.5">
            {CHANNEL_ICONS_LG[log.channel_type] ?? null}
            <span className="capitalize font-medium text-spotify-white">
              {log.channel_type}
            </span>
          </span>
          <span>{time}</span>
        </div>

        <div>
          <h4 className="text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1.5">
            Message
          </h4>
          <p className="text-sm text-spotify-white whitespace-pre-wrap break-words bg-spotify-black/40 rounded-lg p-3 leading-relaxed">
            {log.incoming_message || '-'}
          </p>
        </div>

        {hasSenderInfo && (
          <div>
            <h4 className="text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1.5">
              Sender Info
            </h4>
            <pre className="text-xs text-spotify-silver bg-spotify-black/40 rounded-lg p-3 overflow-x-auto">
              {JSON.stringify(log.sender_info, null, 2)}
            </pre>
          </div>
        )}

        {log.matched_workflows.length > 0 && (
          <div>
            <h4 className="text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1.5">
              Matched Workflows
            </h4>
            <ul className="space-y-1">
              {log.matched_workflows.map((w) => (
                <li
                  key={w.workflow_id}
                  className="text-xs text-spotify-white bg-spotify-black/40 rounded px-3 py-1.5"
                >
                  {w.name}
                </li>
              ))}
            </ul>
          </div>
        )}

        {log.results.length > 0 && (
          <div>
            <h4 className="text-[10px] uppercase tracking-wider text-spotify-lightgray mb-1.5">
              Results
            </h4>
            <div className="space-y-2">
              {log.results.map((r, i) => (
                <div
                  key={i}
                  className="bg-spotify-black/40 rounded-lg p-3 space-y-1.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-spotify-silver font-mono">
                      {r.workflow_id}
                    </span>
                    <StatusBadge status={r.status} />
                  </div>
                  {r.response && (
                    <p className="text-xs text-spotify-silver whitespace-pre-wrap break-words leading-relaxed">
                      {r.response}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}

function LogRow({
  log,
  onSelect,
}: {
  log: RoutingLog;
  onSelect: (log: RoutingLog) => void;
}) {
  const time = new Date(log.created_at).toLocaleString();
  const matchCount = log.matched_workflows.length;
  const workflowNames = log.matched_workflows
    .map((w) => w.name)
    .join(', ');

  return (
    <tr className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors">
      <td className="py-2.5 px-4">
        <span className="flex items-center gap-1.5 text-xs text-spotify-silver">
          {CHANNEL_ICONS[log.channel_type] ?? null}
          <span className="capitalize">{log.channel_type}</span>
        </span>
      </td>
      <td
        className="py-2.5 px-4 text-xs text-spotify-white max-w-[250px] truncate cursor-pointer hover:text-spotify-green transition-colors"
        onClick={() => onSelect(log)}
        title="Click to view full message"
      >
        {log.incoming_message || '-'}
      </td>
      <td className="py-2.5 px-4 text-xs text-spotify-silver">
        {matchCount > 0 ? (
          <span title={workflowNames}>
            {matchCount} workflow{matchCount !== 1 ? 's' : ''}
          </span>
        ) : (
          <span className="text-spotify-lightgray">No match</span>
        )}
      </td>
      <td className="py-2.5 px-4">
        <div className="flex gap-1 flex-wrap">
          {log.results.map((r, i) => (
            <StatusBadge key={i} status={r.status} />
          ))}
          {log.results.length === 0 && (
            <span className="text-[10px] text-spotify-lightgray">-</span>
          )}
        </div>
      </td>
      <td className="py-2.5 px-4 text-xs text-spotify-lightgray whitespace-nowrap">
        {time}
      </td>
    </tr>
  );
}

export default function RoutingLogsTable() {
  const logs = useChannelStore((s) => s.routingLogs);
  const total = useChannelStore((s) => s.routingLogsTotal);
  const fetchLogs = useChannelStore((s) => s.fetchRoutingLogs);
  const loading = useChannelStore((s) => s.loading);
  const error = useChannelStore((s) => s.routingLogsError);
  const [selectedLog, setSelectedLog] = useState<RoutingLog | null>(null);

  useEffect(() => {
    fetchLogs(20);
  }, [fetchLogs]);

  if (logs.length === 0 && error) {
    return (
      <p role="alert" className="mt-8 text-sm text-spotify-red">
        The routing logs could not be loaded: {error}
      </p>
    );
  }
  if (logs.length === 0 && !loading) return null;

  return (
    <div className="mt-8">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider">
          Routing Logs
        </h3>
        {total > 0 && (
          <span className="text-[10px] text-spotify-lightgray">
            {total} total
          </span>
        )}
      </div>

      {loading && logs.length === 0 && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="animate-spin text-spotify-green" size={20} />
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="table-cards w-full text-sm text-left">
          <thead>
            <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
              <th className="py-2 px-4">Channel</th>
              <th className="py-2 px-4">Message</th>
              <th className="py-2 px-4">Matched</th>
              <th className="py-2 px-4">Status</th>
              <th className="py-2 px-4">Time</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <LogRow key={log.id} log={log} onSelect={setSelectedLog} />
            ))}
          </tbody>
        </table>
      </div>

      <LogDetailModal
        log={selectedLog}
        onClose={() => setSelectedLog(null)}
      />
    </div>
  );
}
