import { Hash, Activity, TrendingUp, Cpu, DollarSign, Loader2 } from 'lucide-react';
import type { UsageSummary } from '../../types/observability';
import { cachedShare, formatTokens } from '../../utils/tokens';

function formatCost(n: number): string {
  if (n >= 1) return `$${n.toFixed(2)}`;
  if (n >= 0.01) return `$${n.toFixed(3)}`;
  if (n > 0) return `$${n.toFixed(4)}`;
  return '$0.00';
}

const cards = [
  {
    key: 'total_tokens' as const,
    label: 'Total Tokens',
    icon: Hash,
    format: (s: UsageSummary) => formatTokens(s.total_tokens),
    subtitle: (s: UsageSummary) => {
      const share = cachedShare(s);
      return share && `${share} of input cached`;
    },
  },
  {
    key: 'total_cost' as const,
    label: 'Total Cost',
    icon: DollarSign,
    format: (s: UsageSummary) => formatCost(s.total_cost),
    subtitle: (s: UsageSummary) =>
      s.total_cost > 0
        ? `P: ${formatCost(s.prompt_tokens_cost)} / C: ${formatCost(s.completion_tokens_cost)}`
        : undefined,
  },
  {
    key: 'total_runs' as const,
    label: 'Total Runs',
    icon: Activity,
    format: (s: UsageSummary) => formatTokens(s.total_runs),
  },
  {
    key: 'avg' as const,
    label: 'Avg Tokens / Run',
    icon: TrendingUp,
    format: (s: UsageSummary) => formatTokens(Math.round(s.avg_tokens_per_run)),
  },
  {
    key: 'top_model' as const,
    label: 'Top Model',
    icon: Cpu,
    format: (s: UsageSummary) => s.top_model || '-',
  },
];

interface Props {
  summary: UsageSummary | null;
  loading?: boolean;
}

export default function SummaryCards({ summary, loading }: Props) {
  return (
    <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
      {cards.map((c) => (
        <div
          key={c.key}
          className="bg-surface border border-line rounded-lg p-4 min-w-0 flex flex-col gap-2"
        >
          <div className="flex items-center gap-2 text-ink-subtle text-xs">
            <c.icon size={14} />
            <span>{c.label}</span>
          </div>
          {loading ? (
            <span className="text-xl font-semibold text-ink animate-pulse">-</span>
          ) : (
            <>
              <span className="text-xl font-semibold text-ink break-words">
                {summary ? c.format(summary) : '-'}
              </span>
              {'subtitle' in c && c.subtitle && summary && c.subtitle(summary) && (
                <span className="text-xs text-ink-subtle">
                  {c.subtitle(summary)}
                </span>
              )}
            </>
          )}
        </div>
      ))}
    </div>
  );
}
