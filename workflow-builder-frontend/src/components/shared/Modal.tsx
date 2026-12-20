import React, { useId, useRef } from 'react';
import { X } from 'lucide-react';
import { useDialog } from '../../hooks/useDialog';

type ModalSize = 'default' | 'wide' | 'large';

/** What is asked when a person leaves a form with Escape or a click outside, with something typed in it. */
const DISCARD = 'Close without saving? What you typed will be lost.';

interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  wide?: boolean;
  size?: ModalSize;
  /**
   * Something was typed that Escape or a click outside would throw away: both then ask first. Close and Cancel,
   * which say plainly what they do, close at once.
   */
  hasUnsavedInput?: boolean;
}

function widthClasses(size: ModalSize): string {
  switch (size) {
    case 'wide':
      return 'w-[800px] max-w-[calc(100vw-1.5rem)]';
    case 'large':
      return 'max-w-[1100px] w-[92vw] max-md:w-[calc(100vw-1.5rem)]';
    default:
      return 'w-[520px] max-w-[calc(100vw-1.5rem)]';
  }
}

function contentMinHeight(size: ModalSize): string {
  return size === 'large' ? 'min-h-[75vh]' : '';
}

export default function Modal({ open, onClose, title, children, wide, size: sizeProp, hasUnsavedInput }: ModalProps) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const effectiveSize: ModalSize = sizeProp ?? (wide ? 'wide' : 'default');

  const closeUnlessTyped = () => {
    if (!hasUnsavedInput || window.confirm(DISCARD)) onClose();
  };
  useDialog(panelRef, open, closeUnlessTyped);

  if (!open) return null;

  return (
    <div
      ref={overlayRef}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === overlayRef.current) closeUnlessTyped();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`outline-none bg-spotify-darkgray rounded-xl shadow-2xl border border-spotify-gray
          flex flex-col max-h-[90dvh] ${widthClasses(effectiveSize)}`}
      >
        <div className="flex items-center justify-between px-4 sm:px-6 py-4 border-b border-spotify-gray">
          <h2 id={titleId} className="text-lg font-bold text-spotify-white min-w-0 break-words">{title}</h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="text-spotify-silver hover:text-spotify-white transition-colors"
          >
            <X size={20} />
          </button>
        </div>
        <div className={`flex-1 min-h-0 flex flex-col overflow-y-auto px-4 sm:px-6 py-4 ${contentMinHeight(effectiveSize)}`}>{children}</div>
      </div>
    </div>
  );
}
