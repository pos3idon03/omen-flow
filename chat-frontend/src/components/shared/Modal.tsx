import React, { useId, useRef } from 'react';
import { X } from 'lucide-react';
import { useDialog } from '../../hooks/useDialog';

/** What is asked when a person leaves a form with Escape or a click outside, with something typed in it. */
const DISCARD = 'Close without saving? What you typed will be lost.';

interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  wide?: boolean;
  /**
   * Something was typed that Escape or a click outside would throw away: both then ask first. Close and Cancel,
   * which say plainly what they do, close at once.
   */
  hasUnsavedInput?: boolean;
}

export default function Modal({ open, onClose, title, children, wide, hasUnsavedInput }: ModalProps) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  const closeUnlessTyped = () => {
    if (!hasUnsavedInput || window.confirm(DISCARD)) onClose();
  };
  useDialog(panelRef, open, closeUnlessTyped);

  if (!open) return null;

  return (
    <div
      ref={overlayRef}
      className="fixed inset-0 z-50 flex items-end md:items-center justify-center bg-black/60 backdrop-blur-sm"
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
        className={`bg-spotify-darkgray shadow-2xl border border-spotify-gray flex flex-col focus:outline-none
          w-full rounded-t-xl md:rounded-xl max-h-[85dvh] md:max-h-[90dvh]
          md:mx-4 ${wide ? 'md:max-w-[800px]' : 'md:max-w-[520px]'}`}
      >
        <div className="flex items-center justify-between px-4 md:px-6 py-3 md:py-4 border-b border-spotify-gray">
          <h2 id={titleId} className="text-base md:text-lg font-bold text-spotify-white pr-2 break-words">{title}</h2>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="min-w-[44px] min-h-[44px] -my-2 -mr-3 flex items-center justify-center rounded-full focus-visible:ring-2 focus-visible:ring-spotify-green text-spotify-silver hover:text-spotify-white transition-colors shrink-0"
          >
            <X size={20} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 md:px-6 py-4">{children}</div>
      </div>
    </div>
  );
}
