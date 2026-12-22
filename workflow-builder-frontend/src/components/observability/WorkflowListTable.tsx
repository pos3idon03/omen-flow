import { Link } from 'react-router-dom';
import { Loader2 } from 'lucide-react';
import type { WorkflowListItem } from '../../types/observability';
import { useTableSort } from '../../hooks/useTableSort';
import { cachedTokens, formatTokens } from '../../utils/tokens';
import SortableHeader from '../shared/SortableHeader';

interface Props {
  workflows: WorkflowListItem[];
  total: number;
  loading: boolean;
}

const SORTABLE_COLUMNS: { key: string; label: string }[] = [
  { key: 'total_runs', label: 'Total Runs' },
  { key: 'prompt_tokens', label: 'Input Tokens' },
  { key: 'cached_prompt_tokens', label: 'Cached' },
  { key: 'completion_tokens', label: 'Output Tokens' },
  { key: 'total_tokens', label: 'Total Tokens' },
  { key: 'total_cost', label: 'Total Cost' },
];

// Without this, a row that misses the number sorts last in both directions.
const SORT_VALUES = { cached_prompt_tokens: (item: WorkflowListItem) => item.cached_prompt_tokens ?? 0 };

function formatCost(n: number): string {
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return '$0.00';
}

export default function WorkflowListTable({ workflows, total, loading }: Props) {
  const { sortedItems, sortKey, sortDirection, onSort } = useTableSort<WorkflowListItem>({
    items: workflows,
    defaultSortKey: 'total_cost',
    defaultDirection: 'desc',
    accessors: SORT_VALUES,
  });

  return (
    <div className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-6">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-bold text-spotify-white uppercase tracking-wider">
          Workflows
        </h3>
        {total > 0 && (
          <span className="text-[10px] text-spotify-lightgray">
            {total} total
          </span>
        )}
      </div>

      {loading && workflows.length === 0 && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="animate-spin text-spotify-green" size={20} />
        </div>
      )}

      {!loading && workflows.length === 0 && (
        <p className="text-spotify-silver text-sm text-center py-6">
          No data retrieved
        </p>
      )}

      {workflows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="table-cards w-full text-sm text-left">
            <thead>
              <tr className="border-b border-spotify-gray text-spotify-lightgray text-[10px] uppercase tracking-wider">
                <th className="py-2 px-4">Workflow</th>
                {SORTABLE_COLUMNS.map((col) => (
                  <SortableHeader
                    key={col.key}
                    label={col.label}
                    sortKey={col.key}
                    activeSortKey={sortKey}
                    direction={sortDirection}
                    onSort={onSort}
                  />
                ))}
                <th className="py-2 px-4">Details</th>
              </tr>
            </thead>
            <tbody>
              {sortedItems.map((wf) => (
                <tr key={wf.workflow_id} className="border-b border-spotify-gray/50 hover:bg-spotify-gray/30 transition-colors">
                  <td className="py-3 px-4">
                    <span className="text-spotify-white font-medium">
                      {wf.workflow_name || 'Unknown workflow'}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver">
                    {wf.total_runs}
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver">
                    {formatTokens(wf.prompt_tokens)}
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver whitespace-nowrap">
                    {cachedTokens(wf) ?? '–'}
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver">
                    {formatTokens(wf.completion_tokens)}
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver">
                    {formatTokens(wf.total_tokens)}
                  </td>
                  <td className="py-3 px-4 text-xs text-spotify-silver">
                    {formatCost(wf.total_cost)}
                  </td>
                  <td className="py-3 px-4">
                    <Link
                      to={`/observability/workflows/${encodeURIComponent(wf.workflow_id)}`}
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
      )}
    </div>
  );
}
