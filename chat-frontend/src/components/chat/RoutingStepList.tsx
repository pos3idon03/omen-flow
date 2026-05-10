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
              <div className="w-4 h-px bg-spotify-lightgray/40 mx-0.5" />
            )}
            <div
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-medium border ${
                isActive
                  ? 'bg-spotify-green/10 text-spotify-green border-spotify-green/30'
                  : 'bg-spotify-gray/40 text-spotify-silver border-spotify-gray/60'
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
