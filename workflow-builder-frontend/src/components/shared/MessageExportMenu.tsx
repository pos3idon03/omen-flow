import { useState, useRef, useEffect } from 'react';
import { Download, FileText, Globe, FileType, Presentation, Loader2 } from 'lucide-react';
import { exportMessage, type ExportFormat } from '../../api/export';
import { useUIStore } from '../../stores/uiStore';
import Pop from './Pop';

interface MessageExportMenuProps {
  markdown: string;
}

const FORMAT_OPTIONS: { format: ExportFormat; label: string; icon: typeof FileText }[] = [
  { format: 'docx', label: 'Word', icon: FileText },
  { format: 'pdf', label: 'PDF', icon: FileType },
  { format: 'html', label: 'HTML', icon: Globe },
  { format: 'pptx', label: 'PowerPoint', icon: Presentation },
];

export default function MessageExportMenu({ markdown }: MessageExportMenuProps) {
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
      const result = await exportMessage({ markdown, format });
      window.open(result.signed_url, '_blank', 'noopener,noreferrer');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setLoading(null);
      setOpen(false);
    }
  };

  if (!markdown.trim()) return null;

  return (
    <div ref={menuRef} className="relative inline-block">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 text-xs text-ink-subtle hover:text-ink transition-colors"
        title="Export message"
      >
        <Download size={11} />
        Export
      </button>

      {open && (
        <Pop className="menu absolute bottom-full left-0 mb-1 origin-bottom-left min-w-[160px]">
          {FORMAT_OPTIONS.map(({ format, label, icon: Icon }) => (
            <button
              key={format}
              type="button"
              onClick={() => handleExport(format)}
              disabled={!!loading}
              className="menu-item"
            >
              {loading === format ? <Loader2 size={16} className="animate-spin" /> : <Icon size={16} />}
              {label}
            </button>
          ))}
        </Pop>
      )}
    </div>
  );
}
