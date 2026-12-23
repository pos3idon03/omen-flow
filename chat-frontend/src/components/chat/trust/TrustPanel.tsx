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
    <div className="mt-2 rounded-lg border border-line bg-surface overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between px-3 py-2 hover:bg-surface-sunken/60 transition-colors"
      >
        <div className="flex items-center gap-2">
          {isPending ? (
            <Loader2 size={12} className="text-accent-ink animate-spin" />
          ) : (
            <ShieldCheck
              size={12}
              className={isCompleted ? 'text-success' : 'text-danger'}
            />
          )}
          <span className="text-xs font-medium text-ink-muted">
            {isPending
              ? 'Auditing in progress...'
              : isFailed
                ? 'Audit failed'
                : 'Trust Report'}
          </span>
          {isCompleted && evaluation.overallScore !== null && (
            <span className="text-xs font-mono text-ink-subtle">
              {Math.round(evaluation.overallScore * 100)}%
            </span>
          )}
        </div>
        {expanded ? (
          <ChevronDown size={12} className="text-ink-subtle" />
        ) : (
          <ChevronRight size={12} className="text-ink-subtle" />
        )}
      </button>

      {expanded && (
        <div className="px-3 pb-3 space-y-3 border-t border-line">
          {evaluation.pathTaken.length > 0 && (
            <div className="pt-2">
              <p className="text-xs font-medium text-ink-subtle mb-1.5">
                Process Tracker
              </p>
              <ProcessTracker pathTaken={evaluation.pathTaken} />
            </div>
          )}

          {isCompleted && evaluation.overallScore !== null && (
            <div>
              <p className="text-xs font-medium text-ink-subtle mb-1.5">
                Confidence
              </p>
              <ConfidenceGauge score={evaluation.overallScore} />
            </div>
          )}

          {isCompleted && evaluation.dimensions.length > 0 && (
            <div>
              <p className="text-xs font-medium text-ink-subtle mb-1.5">
                Logic Breakdown
              </p>
              <LogicBreakdown dimensions={evaluation.dimensions} />
            </div>
          )}

          {isPending && (
            <div className="flex items-center gap-2 pt-2">
              <Loader2 size={10} className="text-accent-ink animate-spin" />
              <span className="text-xs text-ink-subtle">
                Running system audits...
              </span>
            </div>
          )}

          {isFailed && (
            <p className="text-xs text-danger pt-2">
              The audit could not be completed. The agent response is still valid.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
