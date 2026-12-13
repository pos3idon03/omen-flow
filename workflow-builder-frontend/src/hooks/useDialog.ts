import { useEffect, useRef, type RefObject } from 'react';

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Open dialogs, the newest last. Only the newest answers the keyboard. */
const open: symbol[] = [];

/**
 * Keyboard rules of a dialog. The focus goes in when it opens and back to what had it before. Tab stays inside.
 * Escape closes it, unless `escapeCloses` is false (closing would lose what was typed). The panel needs tabIndex -1.
 */
export function useDialog(
  panel: RefObject<HTMLElement>,
  isOpen: boolean,
  onClose: () => void,
  escapeCloses = true,
) {
  const close = useRef(onClose);
  close.current = onClose;
  const escapes = useRef(escapeCloses);
  escapes.current = escapeCloses;

  // Read while rendering: a field with autoFocus has the focus by the time an effect runs, and is not what to go back to.
  const opener = useRef<HTMLElement | null>(null);
  if (!isOpen) opener.current = null;
  else if (!opener.current) opener.current = document.activeElement as HTMLElement | null;

  useEffect(() => {
    if (!isOpen) return;
    const id = Symbol('dialog');
    open.push(id);
    const before = opener.current;
    // A panel that slides in is not focusable in its first frame: try again for a few frames.
    let frames = 0;
    let retry = 0;
    const takeFocus = () => {
      const at = document.activeElement;
      if (!panel.current || panel.current.contains(at)) return;
      panel.current.focus();
      if (!panel.current.contains(document.activeElement) && frames++ < 12) retry = requestAnimationFrame(takeFocus);
    };
    takeFocus();

    const onKey = (e: KeyboardEvent) => {
      if (open[open.length - 1] !== id || !panel.current) return;
      if (e.key === 'Escape') {
        if (escapes.current) close.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (items.length === 0) {
        e.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const at = document.activeElement;
      const outside = !panel.current.contains(at) || at === panel.current;
      if (e.shiftKey && (outside || at === first)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (outside || at === last)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      cancelAnimationFrame(retry);
      document.removeEventListener('keydown', onKey);
      open.splice(open.indexOf(id), 1);
      before?.focus?.();
    };
  }, [isOpen, panel]);
}
