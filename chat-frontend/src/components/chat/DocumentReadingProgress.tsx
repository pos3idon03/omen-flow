import { FileText, Eye, Loader2 } from 'lucide-react';
import type { DocumentProgress } from '../../types/execution';

interface DocumentReadingProgressProps {
  progress: DocumentProgress;
}

const STEP_LABELS: Record<string, string> = {
  uploading: 'Uploading document…',
  reading_pages: 'Reading pages…',
  ocr_processing: 'Running OCR…',
  summarizing: 'Summarizing content…',
  processing: 'Processing document…',
};

export default function DocumentReadingProgress({
  progress,
}: DocumentReadingProgressProps) {
  const label = STEP_LABELS[progress.step] ?? 'Processing document…';
  const pct = Math.round(progress.progress * 100);
  const methodLabel =
    progress.method === 'paddleocr'
      ? 'PaddleOCR'
      : progress.method === 'pymupdf'
        ? 'PyMuPDF'
        : progress.method === 'auto'
          ? 'Automatic'
          : null;

  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-2">
        <FileText size={12} className="text-accent-ink shrink-0" />
        <span className="text-xs font-medium text-ink-muted truncate max-w-[180px]">
          {progress.filename}
        </span>
        {methodLabel && (
          <span className="text-xs px-1.5 py-0.5 rounded bg-accent-soft text-accent-ink border border-accent/40">
            {methodLabel}
          </span>
        )}
      </div>

      <div className="flex items-center gap-2">
        {progress.done ? (
          <Eye size={10} className="text-accent-ink shrink-0" />
        ) : (
          <Loader2 size={10} className="animate-spin text-accent-ink shrink-0" />
        )}
        <span className="text-xs text-ink-subtle">{label}</span>
        {progress.page != null && progress.totalPages != null && (
          <span className="text-xs text-ink-subtle">
            ({progress.page}/{progress.totalPages})
          </span>
        )}
      </div>

      <div className="w-full bg-surface-sunken rounded-full h-1 overflow-hidden">
        <div
          className="bg-accent h-1 rounded-full transition-all duration-300 ease-out"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
