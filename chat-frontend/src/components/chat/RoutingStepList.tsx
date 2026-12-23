import { Check, Loader2, Search, BarChart3, Zap } from 'lucide-react';
import type { RoutingStep } from '../../types/execution';

interface RoutingStepListProps {
  steps: RoutingStep[];
}

const STEP_ICONS: Record<string, typeof Search> = {
  analyzing: Search,
  evaluating: BarChart3,
  matched: Zap,
};

export default function RoutingStepList({ steps }: RoutingStepListProps) {
  if (steps.length === 0) return null;

  return (
    <div className="flex items-center gap-2 flex-wrap">
      {steps.map((s, i) => {
        const Icon = STEP_ICONS[s.step] ?? Search;
        const isActive = s.status === 'active';

        return (
          <div key={`${s.step}-${i}`} className="flex items-center gap-1">
            {i > 0 && (
              <div className="w-4 h-px bg-line mx-0.5" />
            )}
            <div
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${
                isActive
                  ? 'bg-accent-soft text-accent-ink border-accent/40'
                  : 'bg-surface-sunken/60 text-ink-muted border-line'
              }`}
            >
              {isActive ? (
                <Loader2 size={10} className="animate-spin shrink-0" />
              ) : (
                <Check size={10} className="shrink-0" />
              )}
              <Icon size={10} className="shrink-0" />
              <span className="truncate max-w-[200px]">{s.detail}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
