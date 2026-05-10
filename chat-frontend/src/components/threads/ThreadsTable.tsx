import { useMemo, useState } from 'react';
import { Trash2, ArrowUp, ArrowDown, ArrowUpDown } from 'lucide-react';
import type { UnifiedThreadRecord } from '../../api/history';

export type SortField = 'job_role_name' | 'conversation_type' | 'title' | 'query' | 'date' | 'time';
export type SortDirection = 'asc' | 'desc';

interface ThreadsTableProps {
  threads: UnifiedThreadRecord[];
  onSelect: (thread: UnifiedThreadRecord) => void;
  onDelete: (thread: UnifiedThreadRecord) => void;
}

const TYPE_LABELS: Record<string, string> = {
  workflow: 'Workflow',
  agent: 'Agent',
  free_planning: 'Free Planning',
  deep_agent: 'Deep Agent',
};

function formatDate(iso: string): string {
  const d = new Date(iso);
  const dd = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const yyyy = d.getFullYear();
  return `${dd}/${mm}/${yyyy}`;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  const hh = String(d.getHours()).padStart(2, '0');
  const min = String(d.getMinutes()).padStart(2, '0');
  return `${hh}:${min}`;
}

function summarizeQuery(query: string | null): string {
  if (!query) return '—';
  const words = query.trim().split(/\s+/);
  if (words.length <= 5) return words.join(' ');
  return words.slice(0, 5).join(' ') + '…';
}

function getDisplayTitle(thread: UnifiedThreadRecord): string {
  return thread.entity_name || 'Not Defined';
}

function getSortValue(thread: UnifiedThreadRecord, field: SortField): string {
  switch (field) {
    case 'job_role_name':
      return (thread.job_role_name || '').toLowerCase();
    case 'conversation_type':
      return (TYPE_LABELS[thread.conversation_type] || thread.conversation_type).toLowerCase();
    case 'title':
      return getDisplayTitle(thread).toLowerCase();
    case 'query':
      return (thread.query || '').toLowerCase();
    case 'date':
    case 'time':
      return thread.created_at;
  }
}

const COLUMNS: { key: SortField; label: string; className?: string }[] = [
  { key: 'job_role_name', label: 'Job Role' },
  { key: 'conversation_type', label: 'Type' },
  { key: 'title', label: 'Title' },
  { key: 'query', label: 'Query', className: 'max-w-[200px]' },
  { key: 'date', label: 'Date' },
  { key: 'time', label: 'Time' },
];

export default function ThreadsTable({ threads, onSelect, onDelete }: ThreadsTableProps) {
  const [sortField, setSortField] = useState<SortField>('date');
  const [sortDir, setSortDir] = useState<SortDirection>('desc');

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDir('asc');
    }
  };

  const sorted = useMemo(() => {
    const copy = [...threads];
    copy.sort((a, b) => {
      const va = getSortValue(a, sortField);
      const vb = getSortValue(b, sortField);
      const cmp = va < vb ? -1 : va > vb ? 1 : 0;
      return sortDir === 'asc' ? cmp : -cmp;
    });
    return copy;
  }, [threads, sortField, sortDir]);

  const SortIcon = ({ field }: { field: SortField }) => {
    if (sortField !== field) return <ArrowUpDown size={12} className="text-spotify-lightgray" />;
    return sortDir === 'asc'
      ? <ArrowUp size={12} className="text-spotify-green" />
      : <ArrowDown size={12} className="text-spotify-green" />;
  };

  if (threads.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-16 text-center px-4">
        <p className="text-sm text-spotify-silver">No threads found</p>
        <p className="text-xs text-spotify-lightgray mt-1">
          Start a conversation by selecting a position from the sidebar.
        </p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-spotify-gray bg-spotify-darkgray">
            {COLUMNS.map((col) => (
              <th
                key={col.key}
                onClick={() => handleSort(col.key)}
                className={`px-4 py-3 font-semibold text-spotify-silver cursor-pointer select-none hover:text-spotify-white transition-colors ${col.className ?? ''}`}
              >
                <div className="flex items-center gap-1.5">
                  {col.label}
                  <SortIcon field={col.key} />
                </div>
              </th>
            ))}
            <th className="px-4 py-3 w-10" />
          </tr>
        </thead>
        <tbody>
          {sorted.map((t) => (
            <tr
              key={t.id}
              onClick={() => onSelect(t)}
              className="group border-b border-spotify-gray/50 cursor-pointer hover:bg-spotify-darkgray transition-colors"
            >
              <td className="px-4 py-3 text-spotify-white whitespace-nowrap">
                {t.job_role_name || '—'}
              </td>
              <td className="px-4 py-3 whitespace-nowrap">
                <span className={`inline-block text-xs px-2 py-0.5 rounded-full font-medium ${
                  t.conversation_type === 'deep_agent'
                    ? 'bg-spotify-green/15 text-spotify-green'
                    : t.conversation_type === 'agent'
                      ? 'bg-blue-100 text-blue-700'
                      : t.conversation_type === 'free_planning'
                        ? 'bg-amber-100 text-amber-700'
                        : 'bg-spotify-gray text-spotify-silver'
                }`}>
                  {TYPE_LABELS[t.conversation_type] || t.conversation_type}
                </span>
              </td>
              <td className="px-4 py-3 text-spotify-white truncate max-w-[200px]">
                {getDisplayTitle(t)}
              </td>
              <td className="px-4 py-3 text-spotify-silver truncate max-w-[200px]">
                {summarizeQuery(t.query)}
              </td>
              <td className="px-4 py-3 text-spotify-silver whitespace-nowrap">
                {formatDate(t.created_at)}
              </td>
              <td className="px-4 py-3 text-spotify-silver whitespace-nowrap">
                {formatTime(t.created_at)}
              </td>
              <td className="px-4 py-3 w-10">
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(t);
                  }}
                  className="opacity-0 group-hover:opacity-100 p-1 rounded text-spotify-lightgray hover:text-spotify-red transition-all"
                >
                  <Trash2 size={14} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
