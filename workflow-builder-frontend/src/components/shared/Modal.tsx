import React, { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';

type ModalSize = 'default' | 'wide' | 'large';

interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  wide?: boolean;
  size?: ModalSize;
}

function widthClasses(size: ModalSize): string {
  switch (size) {
    case 'wide':
      return 'w-[800px]';
    case 'large':
      return 'max-w-[1100px] w-[92vw]';
    default:
      return 'w-[520px]';
  }
}

function contentMinHeight(size: ModalSize): string {
  return size === 'large' ? 'min-h-[75vh]' : '';
}

export default function Modal({ open, onClose, title, children, wide, size: sizeProp }: ModalProps) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const effectiveSize: ModalSize = sizeProp ?? (wide ? 'wide' : 'default');

  useEffect(() => {
    if (!open) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [open, onClose]);

  // Keyboard and screen reader users start in the dialog and go back to where they were.
  useEffect(() => {
    if (!open) return;
    const before = document.activeElement as HTMLElement | null;
    if (!panelRef.current?.contains(before)) panelRef.current?.focus();
    return () => before?.focus?.();
  }, [open]);

  if (!open) return null;

  return (
    <div
      ref={overlayRef}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === overlayRef.current) onClose();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`outline-none bg-spotify-darkgray rounded-xl shadow-2xl border border-spotify-gray
          flex flex-col max-h-[90vh] ${widthClasses(effectiveSize)}`}
      >
        <div className="flex items-center justify-between px-6 py-4 border-b border-spotify-gray">
          <h2 id={titleId} className="text-lg font-bold text-spotify-white">{title}</h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="text-spotify-silver hover:text-spotify-white transition-colors"
          >
            <X size={20} />
          </button>
        </div>
        <div className={`flex-1 min-h-0 flex flex-col overflow-y-auto px-6 py-4 ${contentMinHeight(effectiveSize)}`}>{children}</div>
      </div>
    </div>
  );
}
