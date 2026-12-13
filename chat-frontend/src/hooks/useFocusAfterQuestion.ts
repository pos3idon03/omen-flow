import { useEffect, useRef, type RefObject } from 'react';

/**
 * A question takes the place of the message box, or switches it off. When the box can be used again,
 * this gives it the focus, unless the person has moved on to something else.
 */
export function useFocusAfterQuestion(asked: boolean, running: boolean, box: RefObject<HTMLElement>) {
  const lost = useRef(false);
  useEffect(() => {
    if (asked) {
      lost.current = true;
    } else if (lost.current && !running) {
      lost.current = false;
      const at = document.activeElement;
      if (!at || at === document.body) box.current?.querySelector<HTMLElement>('textarea, input')?.focus();
    }
  }, [asked, running, box]);
}
