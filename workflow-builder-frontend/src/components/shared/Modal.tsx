import React, { useId, useRef } from 'react';
import { X } from 'lucide-react';
import { useDialog } from '../../hooks/useDialog';
import { useExit } from '../../theme/exit';
import { askFirst } from './askFirst';

type ModalSize = 'small' | 'default' | 'wide' | 'large';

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

const WIDTH: Record<ModalSize, string> = {
  small: 'md:max-w-[420px]',
  default: 'md:max-w-[520px]',
  wide: 'md:max-w-[800px]',
  large: 'md:max-w-[1100px]',
};

/** A sheet from the bottom edge on a phone, and a panel in the middle of anything wider. */
export default function Modal({ open, ...props }: ModalProps) {
  return open ? <OpenModal {...props} /> : null;
}

function OpenModal({ onClose, title, children, wide, size = wide ? 'wide' : 'default', hasUnsavedInput }: Omit<ModalProps, 'open'>) {
  const overlayRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  const closeUnlessTyped = async () => {
    const leave = !hasUnsavedInput || await askFirst({
      title: 'Close without saving?',
      text: 'What you typed will be lost.',
      action: 'Close without saving',
      cancel: 'Keep editing',
      danger: true,
    });
    if (leave) onClose();
  };
  useDialog(panelRef, true, () => void closeUnlessTyped());
  useExit(overlayRef);

  return (
    <div
      ref={overlayRef}
      className="scrim fixed inset-0 z-50 flex items-end justify-center md:items-center md:p-4"
      onClick={(e) => {
        if (e.target === overlayRef.current) void closeUnlessTyped();
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`dialog flex max-h-[85dvh] w-full flex-col rounded-t-xl outline-none md:max-h-[90dvh] md:rounded-xl ${WIDTH[size]}`}
      >
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3 md:px-6 md:py-4">
          <h2 id={titleId} className="min-w-0 break-words text-base font-semibold text-ink">{title}</h2>
          <button type="button" aria-label="Close" onClick={onClose} className="btn btn-ghost -my-1 -mr-2 h-8 w-8 shrink-0 p-0">
            <X size={18} aria-hidden />
          </button>
        </div>
        <div className={`flex min-h-0 flex-1 flex-col overflow-y-auto px-4 py-4 md:px-6 ${size === 'large' ? 'min-h-[75vh]' : ''}`}>
          {children}
        </div>
      </div>
    </div>
  );
}
