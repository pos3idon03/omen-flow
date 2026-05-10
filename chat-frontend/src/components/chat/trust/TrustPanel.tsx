import { useState } from 'react';
import { ShieldCheck, Loader2, ChevronDown, ChevronRight } from 'lucide-react';
import type { AgentEvaluation } from '../../../types/evaluation';
import ProcessTracker from './ProcessTracker';
import ConfidenceGauge from './ConfidenceGauge';
import LogicBreakdown from './LogicBreakdown';

interface TrustPanelProps {
  evaluation: AgentEvaluation;
}

export default function TrustPanel({ evaluation }: TrustPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const isPending = evaluation.status === 'pending';
  const isFailed = evaluation.status === 'failed';
  const isCompleted = evaluation.status === 'completed';

  return (
    <div className="mt-2 rounded-xl border border-spotify-gray bg-spotify-darkgray/50 overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between px-3 py-2 hover:bg-spotify-gray/20 transition-colors"
      >
        <div className="flex items-center gap-2">
          {isPending ? (
            <Loader2 size={12} className="text-spotify-green animate-spin" />
          ) : (
            <ShieldCheck
              size={12}
              className={isCompleted ? 'text-spotify-green' : 'text-red-400'}
            />
          )}
          <span className="text-[11px] font-medium text-spotify-silver">
            {isPending
              ? 'Auditing in progress...'
              : isFailed
                ? 'Audit failed'
                : 'Trust Report'}
          </span>
          {isCompleted && evaluation.overallScore !== null && (
            <span className="text-[10px] font-mono text-spotify-lightgray">
              {Math.round(evaluation.overallScore * 100)}%
            </span>
          )}
        </div>
        {expanded ? (
          <ChevronDown size={12} className="text-spotify-lightgray" />
        ) : (
          <ChevronRight size={12} className="text-spotify-lightgray" />
        )}
      </button>

      {expanded && (
        <div className="px-3 pb-3 space-y-3 border-t border-spotify-gray/50">
          {evaluation.pathTaken.length > 0 && (
            <div className="pt-2">
              <p className="text-[9px] font-medium uppercase tracking-wider text-spotify-lightgray mb-1.5">
                Process Tracker
              </p>
              <ProcessTracker pathTaken={evaluation.pathTaken} />
            </div>
          )}

          {isCompleted && evaluation.overallScore !== null && (
            <div>
              <p className="text-[9px] font-medium uppercase tracking-wider text-spotify-lightgray mb-1.5">
                Confidence
              </p>
              <ConfidenceGauge score={evaluation.overallScore} />
            </div>
          )}

          {isCompleted && evaluation.dimensions.length > 0 && (
            <div>
              <p className="text-[9px] font-medium uppercase tracking-wider text-spotify-lightgray mb-1.5">
                Logic Breakdown
              </p>
              <LogicBreakdown dimensions={evaluation.dimensions} />
            </div>
          )}

          {isPending && (
            <div className="flex items-center gap-2 pt-2">
              <Loader2 size={10} className="text-spotify-green animate-spin" />
              <span className="text-[10px] text-spotify-lightgray">
                Running system audits...
              </span>
            </div>
          )}

          {isFailed && (
            <p className="text-[10px] text-red-400 pt-2">
              The audit could not be completed. The agent response is still valid.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
