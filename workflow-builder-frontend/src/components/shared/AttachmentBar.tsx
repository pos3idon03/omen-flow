import { useRef, useState, useCallback } from 'react';
import { Paperclip, X, Image, FileSpreadsheet, Presentation, Mic, FileText, type LucideIcon } from 'lucide-react';
import { ACCEPTED_FILES } from '../../utils/attachments';

const TYPE_ICONS: Record<string, LucideIcon> = {
  image: Image,
  voice: Mic,
  excel: FileSpreadsheet,
  powerpoint: Presentation,
  pdf: FileText,
  text: FileText,
};

function classifyFile(file: File): string {
  const mime = file.type;
  if (mime.startsWith('image/')) return 'image';
  if (mime.startsWith('audio/')) return 'voice';
  const name = file.name.toLowerCase();
  if (name.endsWith('.xlsx') || name.endsWith('.xls')) return 'excel';
  if (name.endsWith('.pptx') || name.endsWith('.ppt')) return 'powerpoint';
  if (mime === 'application/pdf' || name.endsWith('.pdf')) return 'pdf';
  if (/\.(txt|md|csv|html?)$/.test(name)) return 'text';
  return 'unknown';
}

interface AttachmentBarProps {
  files: File[];
  onAdd: (files: File[]) => void;
  onRemove: (index: number) => void;
  disabled?: boolean;
}

export default function AttachmentBar({ files, onAdd, onRemove, disabled }: AttachmentBarProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);

  const handleFiles = useCallback(
    (incoming: FileList | null) => {
      if (!incoming) return;
      onAdd(Array.from(incoming));
    },
    [onAdd],
  );

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragOver(false);
      handleFiles(e.dataTransfer.files);
    },
    [handleFiles],
  );

  return (
    <div className="space-y-2">
      <div
        className={`flex items-center gap-2 rounded-lg border border-dashed px-3 py-2 transition-colors
          ${dragOver ? 'border-spotify-green bg-spotify-green/5' : 'border-spotify-gray'}
          ${disabled ? 'opacity-50 pointer-events-none' : 'cursor-pointer'}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        onClick={() => inputRef.current?.click()}
      >
        <Paperclip size={14} className="text-spotify-lightgray shrink-0" />
        <span className="text-xs text-spotify-lightgray select-none">
          Attach files (images, PDF, Word, Excel, PowerPoint, text, audio) or drag &amp; drop
        </span>
        <input
          ref={inputRef}
          type="file"
          accept={`${ACCEPTED_FILES},.mp3,.wav,.ogg,.webm`}
          multiple
          className="hidden"
          onChange={(e) => {
            handleFiles(e.target.files);
            e.target.value = '';
          }}
        />
      </div>

      {files.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {files.map((file, idx) => {
            const kind = classifyFile(file);
            const Icon = TYPE_ICONS[kind] || Paperclip;
            return (
              <div
                key={`${file.name}-${idx}`}
                className="flex items-center gap-1.5 bg-spotify-gray rounded-full px-3 py-1
                  text-xs text-spotify-silver max-w-[200px]"
              >
                <Icon size={12} className="shrink-0" />
                <span className="truncate">{file.name}</span>
                <button
                  type="button"
                  aria-label={`Remove ${file.name}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onRemove(idx);
                  }}
                  className="ml-auto hover:text-spotify-white transition-colors"
                >
                  <X size={12} />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
