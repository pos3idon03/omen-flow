import { useEffect, useRef } from 'react';

/**
 * For a card that takes the place of the message box: it gets the focus that went with the box.
 * Somebody who works elsewhere stays there.
 */
export function useFocusIfLost<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    const at = document.activeElement;
    if (!at || at === document.body) ref.current?.focus();
  }, []);
  return ref;
}
