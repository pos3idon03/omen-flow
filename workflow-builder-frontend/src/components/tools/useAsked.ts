import { useEffect, useRef, useState } from 'react';

interface Asked<T> {
  /** While a new question is on its way, this is still the answer to the one before. */
  answer?: T;
  error: string;
  loading: boolean;
}

/** Asks the server anew for each `key`, after `wait` ms. An answer to an older question is never shown. */
export function useAsked<T>(ask: (signal: AbortSignal) => Promise<T>, key: string, wait = 0) {
  const [state, setState] = useState<Asked<T>>({ error: '', loading: true });
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(ask);
  latest.current = ask;

  useEffect(() => {
    const asking = new AbortController();
    const { signal } = asking;
    setState(({ answer }) => ({ answer, error: '', loading: true }));
    const timer = setTimeout(() => {
      latest.current(signal).then(
        (answer) => { if (!signal.aborted) setState({ answer, error: '', loading: false }); },
        (err: Error) => { if (!signal.aborted) setState({ error: err.message, loading: false }); },
      );
    }, wait);
    return () => {
      clearTimeout(timer);
      asking.abort();
    };
  }, [key, attempt, wait]);

  return { ...state, again: () => setAttempt((n) => n + 1) };
}
