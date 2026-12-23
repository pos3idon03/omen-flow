import Modal from '../shared/Modal';
import type { TraceEvaluationSummary } from '../../types/observability';

interface Props {
  evaluation: TraceEvaluationSummary;
  threadId: string;
  onClose: () => void;
}

function scoreColor(score: number): string {
  if (score >= 0.8) return 'text-success';
  if (score >= 0.5) return 'text-warning';
  return 'text-danger';
}

function barColor(score: number): string {
  if (score >= 0.8) return 'bg-success';
  if (score >= 0.5) return 'bg-warning';
  return 'bg-danger';
}

export default function EvaluationDetailModal({ evaluation, threadId, onClose }: Props) {
  return (
    <Modal open onClose={onClose} title="Evaluation Details">
      <div>
        <p className="pb-3 text-xs text-ink-subtle font-mono border-b border-line break-all">{threadId}</p>

        {/* Overall score */}
        <div className="py-4 border-b border-line">
          <p className="text-xs text-ink-subtle mb-2">Overall Score</p>
          <div className="flex items-center gap-3">
            <span className={`text-3xl font-semibold ${evaluation.overall_score !== null ? scoreColor(evaluation.overall_score) : 'text-ink-muted'}`}>
              {evaluation.overall_score !== null ? (evaluation.overall_score * 100).toFixed(0) + '%' : 'N/A'}
            </span>
            {evaluation.overall_score !== null && (
              <div className="flex-1 h-2 bg-surface-sunken rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full ${barColor(evaluation.overall_score)}`}
                  style={{ width: `${evaluation.overall_score * 100}%` }}
                />
              </div>
            )}
          </div>
        </div>

        {/* Dimensions */}
        <div className="py-4 border-b border-line space-y-4">
          <p className="text-xs text-ink-subtle">Dimensions</p>
          {evaluation.dimensions.map((dim) => (
            <div key={dim.name}>
              <div className="flex items-center justify-between mb-1">
                <span className="text-xs text-ink font-medium">{dim.name}</span>
                <span className={`text-xs font-semibold ${scoreColor(dim.score)}`}>
                  {(dim.score * 100).toFixed(0)}%
                </span>
              </div>
              <div className="h-1.5 bg-surface-sunken rounded-full overflow-hidden mb-2">
                <div
                  className={`h-full rounded-full ${barColor(dim.score)}`}
                  style={{ width: `${dim.score * 100}%` }}
                />
              </div>
              <p className="text-xs text-ink-muted leading-relaxed">{dim.explanation}</p>
            </div>
          ))}
        </div>

        {/* Path taken */}
        {evaluation.path_taken.length > 0 && (
          <div className="py-4">
            <p className="text-xs text-ink-subtle mb-3">Agent Path</p>
            <div className="flex flex-wrap gap-1.5">
              {evaluation.path_taken.map((step, i) => (
                <span
                  key={i}
                  className="inline-flex items-center gap-1 bg-surface-sunken text-ink-muted text-xs px-2 py-1 rounded"
                >
                  <span className="text-ink-subtle">{i + 1}.</span>
                  {step}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
