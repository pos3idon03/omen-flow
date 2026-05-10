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
      comparisonColor = 'text-spotify-green';
    } else if (diff < 0) {
      comparisonLabel = `${pct}% slower than average`;
      ComparisonIcon = TrendingUp;
      comparisonColor = 'text-amber-400';
    }
  }

  return (
    <div className="flex gap-3">
      <div className="shrink-0 w-8 h-8 rounded-full flex items-center justify-center bg-spotify-green/20">
        <CheckCircle2 size={16} className="text-spotify-green" />
      </div>
      <div className="rounded-2xl rounded-bl-md px-4 py-2.5 bg-spotify-darkgray border border-spotify-green/30 max-w-[85%]">
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center gap-1">
            <Clock size={10} className="text-spotify-silver" />
            <span className="text-[11px] font-medium text-spotify-silver">
              Completed in {formatDuration(actualDuration)}
            </span>
          </div>
          {stepsCount > 0 && (
            <span className="text-[10px] text-spotify-lightgray">
              ({stepsCount} step{stepsCount !== 1 ? 's' : ''})
            </span>
          )}
          {comparisonLabel && ComparisonIcon && (
            <span className={`inline-flex items-center gap-0.5 text-[10px] ${comparisonColor}`}>
              <ComparisonIcon size={10} />
              {comparisonLabel}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
