import { Check, Loader2 } from 'lucide-react';
import { getNodeLabel } from '../../../utils/nodeLabels';

interface ProcessTrackerProps {
  pathTaken: string[];
  activeNode?: string | null;
}

export default function ProcessTracker({ pathTaken, activeNode }: ProcessTrackerProps) {
  if (pathTaken.length === 0) return null;

  return (
    <div className="flex items-center gap-1 flex-wrap">
      {pathTaken.map((node, i) => {
        const isActive = node === activeNode;
        const isLast = i === pathTaken.length - 1;

        return (
          <div key={`${node}-${i}`} className="flex items-center gap-1">
            <div className="flex items-center gap-1.5">
              {isActive ? (
                <div className="w-4 h-4 rounded-full bg-spotify-green/20 flex items-center justify-center">
                  <Loader2 size={10} className="text-spotify-green animate-spin" />
                </div>
              ) : (
                <div className="w-4 h-4 rounded-full bg-spotify-green/20 flex items-center justify-center">
                  <Check size={10} className="text-spotify-green" />
                </div>
              )}
              <span
                className={`text-[10px] font-medium ${
                  isActive ? 'text-spotify-green' : 'text-spotify-silver'
                }`}
              >
                {getNodeLabel(node)}
              </span>
            </div>
            {!isLast && (
              <div className="w-3 h-px bg-spotify-lightgray/50" />
            )}
          </div>
        );
      })}
    </div>
  );
}
