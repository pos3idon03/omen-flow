import { useState, useRef, useEffect } from 'react';
import { Download, FileText, Globe, FileType, Presentation, Loader2 } from 'lucide-react';
import { exportConversation, type ExportFormat } from '../../api/export';
import { useUIStore } from '../../stores/uiStore';

interface ConversationExportMenuProps {
  messages: { role: string; content: string }[];
}

const FORMAT_OPTIONS: { format: ExportFormat; label: string; icon: typeof FileText }[] = [
  { format: 'docx', label: 'Word', icon: FileText },
  { format: 'pdf', label: 'PDF', icon: FileType },
  { format: 'html', label: 'HTML', icon: Globe },
  { format: 'pptx', label: 'PowerPoint', icon: Presentation },
];

export default function ConversationExportMenu({ messages }: ConversationExportMenuProps) {
  const addToast = useUIStore((s) => s.addToast);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState<ExportFormat | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handleClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, [open]);

  const handleExport = async (format: ExportFormat) => {
    if (loading) return;
    setLoading(format);
    try {
      const exportable = messages
        .filter((m) => m.content.trim())
        .map((m) => ({ role: m.role, content: m.content }));
      if (exportable.length === 0) return;
      const result = await exportConversation({ messages: exportable, format });
      window.open(result.signed_url, '_blank', 'noopener,noreferrer');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setLoading(null);
      setOpen(false);
    }
  };

  if (messages.length === 0) return null;

  return (
    <div ref={menuRef} className="relative inline-block">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 px-2 py-1 text-[11px] rounded text-spotify-lightgray hover:text-spotify-white hover:bg-spotify-gray/30 transition-colors"
        title="Export conversation"
      >
        <Download size={12} />
        Export
      </button>

      {open && (
        <div className="absolute top-full right-0 mt-1 bg-spotify-darkgray border border-spotify-gray rounded-md shadow-lg z-50 py-1 min-w-[120px]">
          {FORMAT_OPTIONS.map(({ format, label, icon: Icon }) => (
            <button
              key={format}
              type="button"
              onClick={() => handleExport(format)}
              disabled={!!loading}
              className="flex items-center gap-2 w-full px-3 py-1.5 text-[11px] text-spotify-silver hover:bg-spotify-gray/50 hover:text-spotify-white transition-colors disabled:opacity-50"
            >
              {loading === format ? <Loader2 size={11} className="animate-spin" /> : <Icon size={11} />}
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
