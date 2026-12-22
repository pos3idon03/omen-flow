import { Hash, Activity, TrendingUp, Cpu, DollarSign, Loader2 } from 'lucide-react';
import type { UsageSummary } from '../../types/observability';

function formatNumber(n: number): string {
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

/** Undefined when nothing was read from a cache. Older usage has 0 there, which means that it was not recorded. */
function cachedShare({ prompt_tokens, cached_prompt_tokens }: UsageSummary): string | undefined {
  if (!prompt_tokens || !cached_prompt_tokens) return undefined;
  const percent = Math.round((cached_prompt_tokens / prompt_tokens) * 100);
  return `${percent || '<1'}% of input cached`;
}

const cards = [
  {
    key: 'total_tokens' as const,
    label: 'Total Tokens',
    icon: Hash,
    format: (s: UsageSummary) => formatNumber(s.total_tokens),
    subtitle: cachedShare,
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
    format: (s: UsageSummary) => formatNumber(s.total_runs),
  },
  {
    key: 'avg' as const,
    label: 'Avg Tokens / Run',
    icon: TrendingUp,
    format: (s: UsageSummary) => formatNumber(Math.round(s.avg_tokens_per_run)),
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
          className="bg-spotify-darkgray border border-spotify-gray rounded-lg p-4 min-w-0 flex flex-col gap-2"
        >
          <div className="flex items-center gap-2 text-spotify-lightgray text-xs uppercase tracking-wider">
            <c.icon size={14} />
            <span>{c.label}</span>
          </div>
          {loading ? (
            <span className="text-xl font-bold text-spotify-white/30 animate-pulse">-</span>
          ) : (
            <>
              <span className="text-xl font-bold text-spotify-white break-words">
                {summary ? c.format(summary) : '-'}
              </span>
              {'subtitle' in c && c.subtitle && summary && c.subtitle(summary) && (
                <span className="text-[10px] text-spotify-lightgray">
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
