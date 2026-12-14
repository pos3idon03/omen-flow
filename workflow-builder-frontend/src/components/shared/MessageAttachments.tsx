import { Paperclip, Image, FileSpreadsheet, Presentation, FileText, Mic, type LucideIcon } from 'lucide-react';
import type { Attachment } from '../../types/execution';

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

export { truncateName };
