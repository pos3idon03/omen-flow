import { useRef, useState, useCallback } from 'react';
import { Paperclip, X, Image, FileSpreadsheet, Presentation, Mic, FileText } from 'lucide-react';

const ACCEPTED_TYPES =
  '.jpg,.jpeg,.png,.gif,.webp,.xlsx,.xls,.pptx,.ppt,.mp3,.wav,.ogg,.webm,.pdf,.docx,.doc';

const TYPE_ICONS: Record<string, React.ElementType> = {
  image: Image,
  voice: Mic,
  excel: FileSpreadsheet,
  powerpoint: Presentation,
  pdf: FileText,
};

function classifyFile(file: File): string {
  const mime = file.type;
  if (mime.startsWith('image/')) return 'image';
  if (mime.startsWith('audio/')) return 'voice';
  const name = file.name.toLowerCase();
  if (name.endsWith('.xlsx') || name.endsWith('.xls')) return 'excel';
  if (name.endsWith('.pptx') || name.endsWith('.ppt')) return 'powerpoint';
  if (mime === 'application/pdf' || name.endsWith('.pdf')) return 'pdf';
  return 'unknown';
}

interface AttachmentBarProps {
  files: File[];
  onAdd: (files: File[]) => void;
  onRemove: (index: number) => void;
  disabled?: boolean;
  /** When true, only render the attach button — file chips are rendered externally. */
  hideFiles?: boolean;
}

export { classifyFile, TYPE_ICONS };

export default function AttachmentBar({ files, onAdd, onRemove, disabled, hideFiles }: AttachmentBarProps) {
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
    <div
      className="space-y-2"
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={handleDrop}
    >
      <button
        type="button"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs
          transition-all duration-150 active:scale-95 disabled:opacity-50 disabled:pointer-events-none
          ${
            dragOver
              ? 'bg-spotify-green/20 text-spotify-green'
              : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white hover:bg-spotify-line/30'
          }`}
      >
        <Paperclip size={12} />
        <span>Attach</span>
      </button>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED_TYPES}
        multiple
        className="hidden"
        onChange={(e) => {
          handleFiles(e.target.files);
          e.target.value = '';
        }}
      />

      {!hideFiles && files.length > 0 && (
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
