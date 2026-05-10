import { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import type { EvaluationDimension } from '../../../types/evaluation';
import { getConfidenceLabel } from '../../../utils/nodeLabels';

interface LogicBreakdownProps {
  dimensions: EvaluationDimension[];
}

function DimensionRow({ dim, defaultOpen }: { dim: EvaluationDimension; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const { level } = getConfidenceLabel(dim.score);

  const barColor = {
    high: 'bg-green-500',
    medium: 'bg-amber-500',
    low: 'bg-red-500',
  }[level];

  return (
    <div className="border border-spotify-gray rounded-lg overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between px-3 py-2 text-left hover:bg-spotify-gray/30 transition-colors"
      >
        <div className="flex items-center gap-2 min-w-0">
          {open ? (
            <ChevronDown size={12} className="text-spotify-lightgray shrink-0" />
          ) : (
            <ChevronRight size={12} className="text-spotify-lightgray shrink-0" />
          )}
          <span className="text-xs font-medium text-spotify-silver truncate">
            {dim.name}
          </span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <div className="w-16 h-1.5 rounded-full bg-spotify-gray overflow-hidden">
            <div
              className={`h-full rounded-full ${barColor} transition-all duration-500`}
              style={{ width: `${Math.round(dim.score * 100)}%` }}
            />
          </div>
          <span className="text-[10px] font-mono text-spotify-lightgray w-8 text-right">
            {Math.round(dim.score * 100)}%
          </span>
        </div>
      </button>
      {open && (
        <div className="px-3 pb-3 pt-1 border-t border-spotify-gray/50">
          <p className="text-[11px] text-spotify-silver leading-relaxed">
            {dim.explanation || 'No explanation provided.'}
          </p>
        </div>
      )}
    </div>
  );
}

export default function LogicBreakdown({ dimensions }: LogicBreakdownProps) {
  if (dimensions.length === 0) return null;

  return (
    <div className="space-y-1.5">
      {dimensions.map((dim, i) => (
        <DimensionRow key={dim.name} dim={dim} defaultOpen={i === 0} />
      ))}
    </div>
  );
}
