import { useLayoutEffect, type RefObject } from 'react';

/** Longer than the longest way out in theme.css. */
const GONE_MS = 220;

/**
 * Plays the way out of something that React has already removed: a copy of it stays for a moment and fades. The copy
 * is only a picture: nothing in it can be pressed, focused or read out. So whoever closes it need not wait for it.
 * Use it in a component that is itself taken away on close, while its element is still in the page.
 */
export function useExit(ref: RefObject<HTMLElement>) {
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    return () => {
      if (typeof node.animate !== 'function' || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
      const box = node.getBoundingClientRect();
      if (box.width === 0) return;
      const copy = node.cloneNode(true) as HTMLElement;
      const from = [node, ...node.querySelectorAll<HTMLElement>('*')];
      const to = [copy, ...copy.querySelectorAll<HTMLElement>('*')];
      const scrolled = from.map((el) => el.scrollTop);
      to.forEach((el, i) => {
        for (const name of ['id', 'role', 'aria-modal', 'aria-live', 'autofocus', 'name']) el.removeAttribute(name);
        if (el instanceof HTMLTextAreaElement) el.value = (from[i] as HTMLTextAreaElement).value;
      });
      copy.setAttribute('aria-hidden', 'true');
      copy.setAttribute('inert', '');
      copy.classList.add('leaving');
      Object.assign(copy.style, {
        position: 'fixed', inset: 'auto', left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`,
        height: `${box.height}px`, margin: '0', transform: 'none', pointerEvents: 'none',
      });
      queueMicrotask(() => {
        // In development React runs this once without taking the element away.
        if (node.isConnected) return;
        document.body.appendChild(copy);
        to.forEach((el, i) => { if (scrolled[i]) el.scrollTop = scrolled[i]; });
        window.setTimeout(() => copy.remove(), GONE_MS);
      });
    };
  }, [ref]);
}
