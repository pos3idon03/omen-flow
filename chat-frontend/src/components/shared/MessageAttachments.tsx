import { useState } from 'react';
import { Paperclip, Image, FileSpreadsheet, Presentation, FileText, Mic, Download, Loader2 } from 'lucide-react';
import type { Attachment } from '../../types/execution';
import { isSignedAddress } from '../../api/storedFile';
import { openStoredFile } from '../../utils/openStoredFile';

const TYPE_ICONS: Record<string, React.ElementType> = {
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

function AttachmentChip({ att }: { att: Attachment }) {
  const [refreshing, setRefreshing] = useState(false);
  const Icon = TYPE_ICONS[att.file_type] || Paperclip;

  // Its address is never opened, only the one that the server gives for it.
  const isStored = !!att.storage_path || isSignedAddress(att.file_url);

  const handleClick = async () => {
    if (refreshing) return;
    setRefreshing(true);
    await openStoredFile(att.file_url, att.storage_path || undefined);
    setRefreshing(false);
  };

  const look = 'inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] border';
  const content = (
    <>
      <Icon size={10} className="shrink-0" aria-hidden />
      {truncateName(att.original_name)}
    </>
  );

  if (!isStored) return <span className={`${look} bg-black/15 border-white/15`}>{content}</span>;

  return (
    <button
      type="button"
      onClick={handleClick}
      aria-disabled={refreshing}
      aria-label={`Download ${att.original_name}`}
      title={`Download ${att.original_name}`}
      className={`${look} bg-spotify-green/15 border-spotify-green/30 hover:bg-spotify-green/25 transition-colors [@media(pointer:coarse)]:min-h-11 focus:outline-none focus-visible:ring-2 focus-visible:ring-current`}
    >
      {content}
      {refreshing
        ? <Loader2 size={9} aria-hidden className="shrink-0 opacity-70 animate-spin motion-reduce:animate-none" />
        : <Download size={9} aria-hidden className="shrink-0 opacity-70" />}
    </button>
  );
}

export default function MessageAttachments({ attachments }: MessageAttachmentsProps) {
  if (attachments.length === 0) return null;

  return (
    <div className="mb-1.5">
      {attachments.length > 1 && (
        <p className="text-[10px] opacity-70 mb-1">
          <Paperclip size={9} className="inline mr-0.5 -mt-px" />
          {attachments.length} files attached
        </p>
      )}
      <div className="flex flex-wrap gap-1">
        {attachments.map((att, i) => (
          <AttachmentChip key={i} att={att} />
        ))}
      </div>
    </div>
  );
}

export { truncateName };
