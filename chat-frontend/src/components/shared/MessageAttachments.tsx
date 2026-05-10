import { useState } from 'react';
import { Paperclip, Image, FileSpreadsheet, Presentation, FileText, Mic, Download, Loader2 } from 'lucide-react';
import type { Attachment } from '../../types/execution';
import { refreshSignedUrl } from '../../api/chat';
import { isSupabaseSignedUrl } from '../../utils/markdownLinks';

const TYPE_ICONS: Record<string, React.ElementType> = {
  image: Image,
  voice: Mic,
  excel: FileSpreadsheet,
  powerpoint: Presentation,
  pdf: FileText,
  document: FileText,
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

  const needsRefresh = att.file_url && isSupabaseSignedUrl(att.file_url);

  const handleClick = async (e: React.MouseEvent) => {
    if (!needsRefresh) return;
    e.preventDefault();
    if (refreshing) return;
    setRefreshing(true);
    try {
      const freshUrl = await refreshSignedUrl({
        storagePath: att.storage_path || undefined,
        signedUrl: att.file_url,
      });
      window.open(freshUrl, '_blank', 'noopener,noreferrer');
    } catch {
      window.open(att.file_url, '_blank', 'noopener,noreferrer');
    } finally {
      setRefreshing(false);
    }
  };

  const chip = (
    <span
      className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] border ${
        att.file_url
          ? 'bg-spotify-green/15 border-spotify-green/30 hover:bg-spotify-green/25 cursor-pointer transition-colors'
          : 'bg-black/15 border-white/15'
      }`}
    >
      <Icon size={10} className="shrink-0" />
      {truncateName(att.original_name)}
      {att.file_url && (
        refreshing
          ? <Loader2 size={9} className="shrink-0 opacity-70 animate-spin" />
          : <Download size={9} className="shrink-0 opacity-70" />
      )}
    </span>
  );

  if (!att.file_url) return chip;

  if (needsRefresh) {
    return (
      <a
        href={att.file_url}
        onClick={handleClick}
        title={`Download ${att.original_name}`}
      >
        {chip}
      </a>
    );
  }

  return (
    <a
      href={att.file_url}
      target="_blank"
      rel="noopener noreferrer"
      download={att.original_name}
      title={`Download ${att.original_name}`}
    >
      {chip}
    </a>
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
