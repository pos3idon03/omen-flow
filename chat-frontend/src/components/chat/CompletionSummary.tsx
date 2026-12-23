import { CheckCircle2, TrendingDown, TrendingUp, Clock } from 'lucide-react';

interface CompletionSummaryProps {
  actualDuration: number;
  stepsCount: number;
  expectedDuration: number | null;
}

function formatDuration(ms: number): string {
  const totalSec = Math.round(ms / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const min = Math.floor(totalSec / 60);
  const sec = totalSec % 60;
  return sec > 0 ? `${min}m ${sec}s` : `${min}m`;
}

export default function CompletionSummary({
  actualDuration,
  stepsCount,
  expectedDuration,
}: CompletionSummaryProps) {
  if (actualDuration <= 0) return null;

  let comparisonLabel: string | null = null;
  let ComparisonIcon: typeof TrendingDown | null = null;
  let comparisonColor = '';

  if (expectedDuration && expectedDuration > 0) {
    const diff = expectedDuration - actualDuration;
    const pct = Math.round(Math.abs(diff / expectedDuration) * 100);
    if (diff > 0) {
      comparisonLabel = `${pct}% faster than average`;
      ComparisonIcon = TrendingDown;
      comparisonColor = 'text-success';
    } else if (diff < 0) {
      comparisonLabel = `${pct}% slower than average`;
      ComparisonIcon = TrendingUp;
      comparisonColor = 'text-warning';
    }
  }

  return (
    <div className="flex gap-3">
      <div className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center bg-accent-soft">
        <CheckCircle2 size={16} className="text-success" />
      </div>
      <div className="rounded-lg rounded-bl-sm px-4 py-2.5 bg-surface border border-accent/40 max-w-[85%]">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1">
            <Clock size={10} className="text-ink-muted" />
            <span className="text-xs font-medium text-ink-muted">
              Completed in {formatDuration(actualDuration)}
            </span>
          </div>
          {stepsCount > 0 && (
            <span className="text-xs text-ink-subtle">
              ({stepsCount} step{stepsCount !== 1 ? 's' : ''})
            </span>
          )}
          {comparisonLabel && ComparisonIcon && (
            <span className={`inline-flex items-center gap-0.5 text-xs ${comparisonColor}`}>
              <ComparisonIcon size={10} />
              {comparisonLabel}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
