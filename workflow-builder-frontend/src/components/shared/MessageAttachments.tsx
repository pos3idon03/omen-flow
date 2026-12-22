import { useState } from 'react';
import { Download, Loader2, Paperclip, Image, FileSpreadsheet, Presentation, FileText, Mic, type LucideIcon } from 'lucide-react';
import { isSignedAddress } from '../../api/storedFile';
import type { Attachment } from '../../types/execution';
import { fileTypeLabel } from '../../utils/attachments';
import { downloadStoredFile } from '../../utils/downloadStoredFile';
import { VisibleText } from './ActionArguments';
import Button from './Button';

const TYPE_ICONS: Record<string, LucideIcon> = {
  image: Image,
  voice: Mic,
  excel: FileSpreadsheet,
  powerpoint: Presentation,
  pdf: FileText,
  document: FileText,
  text: FileText,
};

function truncateName(name: string, max = 20): string {
  return name.length > max ? name.slice(0, max) + '...' : name;
}

interface MessageAttachmentsProps {
  attachments: Attachment[];
}

export default function MessageAttachments({ attachments }: MessageAttachmentsProps) {
  if (attachments.length === 0) return null;

  return (
    <div className="mb-1.5">
      {attachments.length > 1 && (
        <p className="text-[10px] text-spotify-lightgray mb-1">
          <Paperclip size={9} className="inline mr-0.5 -mt-px" />
          {attachments.length} files attached
        </p>
      )}
      <div className="flex flex-wrap gap-1">
        {attachments.map((att, i) => {
          const Icon = TYPE_ICONS[att.file_type] || Paperclip;
          return (
            <span
              key={i}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] bg-spotify-black/30 text-spotify-silver border border-white/10"
            >
              <Icon size={10} className="shrink-0" />
              {truncateName(att.original_name)}
            </span>
          );
        })}
      </div>
    </div>
  );
}

function FileDownload({ file }: { file: Attachment }) {
  const [state, setState] = useState<'ready' | 'busy' | 'gone' | 'failed'>('ready');
  const Icon = TYPE_ICONS[file.file_type] || Paperclip;
  const isBusy = state === 'busy';
  // Its address is never opened, only the one that the server gives for it.
  const isStored = !!file.storage_path || isSignedAddress(file.file_url);

  const download = () => {
    if (isBusy) return;
    setState('busy');
    downloadStoredFile(file).then(() => setState('ready'), (err) => setState(err.status === 404 ? 'gone' : 'failed'));
  };

  return (
    <li className="rounded-lg border border-spotify-gray bg-spotify-black px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Icon size={16} aria-hidden className="shrink-0 text-spotify-silver" />
        <div className="min-w-0 flex-1 basis-32">
          <p className="text-sm text-spotify-white [overflow-wrap:anywhere]"><VisibleText text={file.original_name} /></p>
          <p className="text-xs text-spotify-lightgray">{fileTypeLabel(file)}</p>
        </div>
        {isStored && (
          <Button
            type="button"
            size="sm"
            variant="secondary"
            onClick={download}
            aria-label={`Download ${file.original_name}`}
            aria-disabled={isBusy}
            className="shrink-0 aria-disabled:opacity-50 [@media(pointer:coarse)]:min-h-11 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
          >
            {isBusy
              ? <Loader2 size={12} aria-hidden className="animate-spin motion-reduce:animate-none" />
              : <Download size={12} aria-hidden />}
            Download
          </Button>
        )}
      </div>
      {!isStored && <p className="mt-1 text-xs text-spotify-silver">This file cannot be downloaded: it is not in the storage of the app.</p>}
      {state === 'gone' && <p role="alert" className="mt-1 text-xs text-spotify-red">This file is no longer there, or you may not open it.</p>}
      {state === 'failed' && <p role="alert" className="mt-1 text-xs text-spotify-red">The file could not be downloaded. Try again.</p>}
    </li>
  );
}

/** The files that an agent made, each with a button that saves it. */
export function FileDownloads({ files }: { files: Attachment[] }) {
  return (
    <ul aria-label="Files from the agent" className="my-2 w-[28rem] max-w-full space-y-2">
      {files.map((file, i) => <FileDownload key={file.storage_path ?? i} file={file} />)}
    </ul>
  );
}

export { truncateName };
