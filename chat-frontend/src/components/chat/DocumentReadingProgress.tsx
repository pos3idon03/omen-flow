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
        <FileText size={12} className="text-spotify-green shrink-0" />
        <span className="text-[10px] font-medium text-spotify-silver truncate max-w-[180px]">
          {progress.filename}
        </span>
        {methodLabel && (
          <span className="text-[9px] px-1.5 py-0.5 rounded bg-spotify-green/10 text-spotify-green border border-spotify-green/20">
            {methodLabel}
          </span>
        )}
      </div>

      <div className="flex items-center gap-2">
        {progress.done ? (
          <Eye size={10} className="text-spotify-green shrink-0" />
        ) : (
          <Loader2 size={10} className="animate-spin text-spotify-green shrink-0" />
        )}
        <span className="text-[10px] text-spotify-lightgray">{label}</span>
        {progress.page != null && progress.totalPages != null && (
          <span className="text-[10px] text-spotify-lightgray">
            ({progress.page}/{progress.totalPages})
          </span>
        )}
      </div>

      <div className="w-full bg-spotify-gray rounded-full h-1 overflow-hidden">
        <div
          className="bg-spotify-green h-1 rounded-full transition-all duration-300 ease-out"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
