import { X } from 'lucide-react';
import type { TraceEvaluationSummary } from '../../types/observability';

interface Props {
  evaluation: TraceEvaluationSummary;
  threadId: string;
  onClose: () => void;
}

function scoreColor(score: number): string {
  if (score >= 0.8) return 'text-green-400';
  if (score >= 0.5) return 'text-yellow-400';
  return 'text-red-400';
}

function barColor(score: number): string {
  if (score >= 0.8) return 'bg-green-500';
  if (score >= 0.5) return 'bg-yellow-500';
  return 'bg-red-500';
}

export default function EvaluationDetailModal({ evaluation, threadId, onClose }: Props) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onClose}>
      <div
        className="bg-spotify-darkgray border border-spotify-gray rounded-xl w-full max-w-lg max-h-[85vh] overflow-y-auto shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-spotify-gray">
          <div>
            <h2 className="text-base font-bold text-spotify-white">Evaluation Details</h2>
            <p className="text-[10px] text-spotify-lightgray font-mono mt-0.5">{threadId}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 text-spotify-silver hover:text-spotify-white transition-colors"
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>

        {/* Overall score */}
        <div className="p-5 border-b border-spotify-gray">
          <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-2">Overall Score</p>
          <div className="flex items-center gap-3">
            <span className={`text-3xl font-bold ${evaluation.overall_score !== null ? scoreColor(evaluation.overall_score) : 'text-spotify-silver'}`}>
              {evaluation.overall_score !== null ? (evaluation.overall_score * 100).toFixed(0) + '%' : 'N/A'}
            </span>
            {evaluation.overall_score !== null && (
              <div className="flex-1 h-2 bg-spotify-gray rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full ${barColor(evaluation.overall_score)}`}
                  style={{ width: `${evaluation.overall_score * 100}%` }}
                />
              </div>
            )}
          </div>
        </div>

        {/* Dimensions */}
        <div className="p-5 border-b border-spotify-gray space-y-4">
          <p className="text-xs text-spotify-lightgray uppercase tracking-wider">Dimensions</p>
          {evaluation.dimensions.map((dim) => (
            <div key={dim.name}>
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs text-spotify-white font-medium">{dim.name}</span>
                <span className={`text-xs font-bold ${scoreColor(dim.score)}`}>
                  {(dim.score * 100).toFixed(0)}%
                </span>
              </div>
              <div className="h-1.5 bg-spotify-gray rounded-full overflow-hidden mb-2">
                <div
                  className={`h-full rounded-full ${barColor(dim.score)}`}
                  style={{ width: `${dim.score * 100}%` }}
                />
              </div>
              <p className="text-[11px] text-spotify-silver leading-relaxed">{dim.explanation}</p>
            </div>
          ))}
        </div>

        {/* Path taken */}
        {evaluation.path_taken.length > 0 && (
          <div className="p-5">
            <p className="text-xs text-spotify-lightgray uppercase tracking-wider mb-3">Agent Path</p>
            <div className="flex flex-wrap gap-1.5">
              {evaluation.path_taken.map((step, i) => (
                <span
                  key={i}
                  className="inline-flex items-center gap-1 bg-spotify-gray/50 text-spotify-silver text-[10px] px-2 py-1 rounded"
                >
                  <span className="text-spotify-lightgray">{i + 1}.</span>
                  {step}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
