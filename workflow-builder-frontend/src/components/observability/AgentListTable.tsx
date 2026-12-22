import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronLeft, ChevronRight, Loader2 } from 'lucide-react';
import type { AgentListItem } from '../../types/observability';
import { useTableSort } from '../../hooks/useTableSort';
import { cachedTokens, formatTokens } from '../../utils/tokens';
import SortableHeader from '../shared/SortableHeader';

interface Props {
  agents: AgentListItem[];
  total: number;
  loading: boolean;
}

const PAGE_SIZE = 10;

const SORTABLE_COLUMNS: { key: string; label: string }[] = [
  { key: 'total_runs', label: 'Total Runs' },
  { key: 'prompt_tokens', label: 'Input Tokens' },
  { key: 'cached_prompt_tokens', label: 'Cached' },
  { key: 'completion_tokens', label: 'Output Tokens' },
  { key: 'total_tokens', label: 'Total Tokens' },
  { key: 'total_cost', label: 'Total Cost' },
];

// Without this, a row that misses the number sorts last in both directions.
const SORT_VALUES = { cached_prompt_tokens: (item: AgentListItem) => item.cached_prompt_tokens ?? 0 };

function formatCost(n: number): string {
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return '$0.00';
}

export default function AgentListTable({ agents, total, loading }: Props) {
  const [page, setPage] = useState(0);

  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<AgentListItem>({
    items: agents,
    defaultSortKey: 'total_cost',
    defaultDirection: 'desc',
    accessors: SORT_VALUES,
  });

  const handleSort = (key: string) => {
    onSort(key);
    setPage(0);
  };

  const totalPages = Math.ceil(sortedItems.length / PAGE_SIZE);
  const paged = sortedItems.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

  return (
    <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider">
          Agents
        </h3>
        {total > 0 && (
          <span className="text-[10px] text-spotify-lightgray">
            {total} total
          </span>
        )}
      </div>

      {loading && agents.length === 0 && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="animate-spin text-spotify-green" size={20} />
        </div>
      )}

      {!loading && agents.length === 0 && (
        <p className="text-spotify-silver text-sm text-center py-6">
          No data retrieved
        </p>
      )}

      {agents.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="table-cards w-full text-sm text-left">
              <thead>
                <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
                  <th className="py-2 px-4">Agent</th>
                  {SORTABLE_COLUMNS.map((col) => (
                    <SortableHeader
                      key={col.key}
                      label={col.label}
                      sortKey={col.key}
                      activeSortKey={sortKey}
                      direction={sortDirection}
                      onSort={handleSort}
                    />
                  ))}
                  <th className="py-2 px-4">Details</th>
                </tr>
              </thead>
              <tbody>
                {paged.map((agent) => (
                  <tr key={agent.agent_name} className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors">
                    <td className="py-3 px-4">
                      <span className="text-spotify-white font-medium">
                        {agent.agent_name || 'Unknown agent'}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {agent.total_runs}
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {formatTokens(agent.prompt_tokens)}
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver whitespace-nowrap">
                      {cachedTokens(agent) ?? '–'}
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {formatTokens(agent.completion_tokens)}
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {formatTokens(agent.total_tokens)}
                    </td>
                    <td className="py-3 px-4 text-xs text-spotify-silver">
                      {formatCost(agent.total_cost)}
                    </td>
                    <td className="py-3 px-4">
                      <Link
                        to={`/observability/agents/${encodeURIComponent(agent.agent_name)}`}
                        className="text-xs text-spotify-green hover:underline"
                      >
                        View details
                      </Link>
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
                onClick={() => setPage(page - 1)}
                disabled={page === 0}
                className="p-1 text-spotify-silver hover:text-spotify-white disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronLeft size={18} />
              </button>
              <span className="text-xs text-spotify-lightgray">
                Page {page + 1} of {totalPages}
              </span>
              <button
                type="button"
                aria-label="Next page"
                onClick={() => setPage(page + 1)}
                disabled={page >= totalPages - 1}
                className="p-1 text-spotify-silver hover:text-spotify-white disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronRight size={18} />
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
