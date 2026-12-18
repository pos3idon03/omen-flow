import { Paperclip, X, Check, AlertCircle, Loader2 } from 'lucide-react';
import { TYPE_ICONS } from './AttachmentBar';
import { classifyFile } from '../../utils/attachmentDisplay';
import { isRefused } from '../../utils/failedRequest';
import type { PendingFile } from '../../hooks/usePendingFiles';

interface PendingFilesProps {
  files: PendingFile[];
  onRetry: (file: File) => void;
  onRemove: (index: number) => void;
  /** Id of the notice that says why the message cannot be sent, for the inputs it describes. */
  heldId: string;
}

/** The chips of the files of a message that is not sent yet. */
export default function PendingFiles({ files, onRetry, onRemove, heldId }: PendingFilesProps) {
  if (files.length === 0) return null;
  const failedCount = files.filter((p) => p.status === 'error').length;

  return (
    <div className="mb-3 flat:mb-0 flat:w-full space-y-2">
      <div className="flex flex-wrap gap-2 max-h-[30dvh] overflow-y-auto">
        {files.map((pending, idx) => {
          const kind = classifyFile(pending.file);
          const Icon = TYPE_ICONS[kind] || Paperclip;
          if (pending.status === 'error') {
            const button = `shrink-0 min-h-[32px] min-w-[32px] flex items-center justify-center
              rounded-full hover:text-spotify-white focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green`;
            return (
              <div
                key={`${pending.file.name}-${idx}`}
                className="flex w-full items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/10 pl-3 pr-1 py-1
                  text-xs text-spotify-silver"
              >
                <AlertCircle size={14} className="shrink-0 text-spotify-red" aria-hidden />
                <p role="alert" className="min-w-0 flex-1 py-1 [overflow-wrap:anywhere]">
                  <span className="font-medium text-spotify-red">{pending.file.name} was not attached.</span>{' '}
                  {pending.error?.message}
                </p>
                {!isRefused(pending.error) && (
                  <button
                    type="button"
                    aria-label={`Try again: ${pending.file.name}`}
                    onClick={() => onRetry(pending.file)}
                    className={`${button} px-2 font-medium underline`}
                  >
                    Try again
                  </button>
                )}
                <button
                  type="button"
                  aria-label={`Remove ${pending.file.name}`}
                  onClick={() => onRemove(idx)}
                  className={button}
                >
                  <X size={14} />
                </button>
              </div>
            );
          }
          return (
            <div
              key={`${pending.file.name}-${idx}`}
              className="flex items-center gap-1.5 rounded-full px-3 py-1 text-xs max-w-[200px] bg-spotify-gray text-spotify-silver"
            >
              <Icon size={12} className="shrink-0" />
              <span className="truncate">{pending.file.name}</span>
              {pending.status === 'uploading'
                ? <Loader2 size={10} className="animate-spin text-spotify-green shrink-0" />
                : <Check size={10} className="text-spotify-green shrink-0" />}
              <button
                type="button"
                aria-label={`Remove ${pending.file.name}`}
                onClick={(e) => {
                  e.stopPropagation();
                  onRemove(idx);
                }}
                // A hit area of 44px (32px on md+); the negative margin keeps the chip as small as it looks.
                className="-m-4 p-4 md:-m-2.5 md:p-2.5 flex shrink-0 items-center justify-center rounded-full hover:text-spotify-white transition-colors
                  focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
              >
                <X size={12} aria-hidden />
              </button>
            </div>
          );
        })}
      </div>
      {failedCount > 0 && (
        <p id={heldId} className="px-1 text-xs text-spotify-silver">
          To send your message, remove the {failedCount > 1 ? 'files that were' : 'file that was'} not attached.
        </p>
      )}
    </div>
  );
}
