import { Check, Loader2 } from 'lucide-react';
import { getNodeLabel } from '../../utils/nodeLabels';
import type { TrajectoryStep } from '../../types/evaluation';

interface AgentStepListProps {
  trajectory: TrajectoryStep[];
  activeNode?: string | null;
}

export default function AgentStepList({ trajectory, activeNode }: AgentStepListProps) {
  if (trajectory.length === 0) return null;

  return (
    <div className="space-y-1.5">
      {trajectory.map((step, i) => {
        const isActive = step.node === activeNode;

        return (
          <div key={`${step.node}-${i}`} className="flex flex-col gap-1">
            <div className="flex items-center gap-1.5">
              {isActive ? (
                <div className="w-4 h-4 rounded-full bg-spotify-green/20 flex items-center justify-center shrink-0">
                  <Loader2 size={10} className="text-spotify-green animate-spin" />
                </div>
              ) : (
                <div className="w-4 h-4 rounded-full bg-spotify-green/20 flex items-center justify-center shrink-0">
                  <Check size={10} className="text-spotify-green" />
                </div>
              )}
              <span
                className={`text-[10px] font-medium truncate ${
                  isActive ? 'text-spotify-green' : 'text-spotify-silver'
                }`}
              >
                {getNodeLabel(step.node)}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
