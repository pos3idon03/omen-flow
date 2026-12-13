import { useCallback, useRef, useState } from 'react';

/**
 * Runs what makes something new once at a time per key: a second request (Enter twice, a double click) while the
 * first has no answer is dropped. `busy` says which are under way, so that their buttons can be disabled.
 */
export function useOnce() {
  const running = useRef(new Set<string>());
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());

  const once = useCallback(async (key: string, work: () => Promise<void>) => {
    if (running.current.has(key)) return;
    running.current.add(key);
    setBusy(new Set(running.current));
    try {
      await work();
    } finally {
      running.current.delete(key);
      setBusy(new Set(running.current));
    }
  }, []);

  return { once, busy };
}
