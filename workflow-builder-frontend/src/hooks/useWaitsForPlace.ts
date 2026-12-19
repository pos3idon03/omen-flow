import { useEffect, useState } from 'react';

const SOON_MS = 3_000;

export const WAITS_FOR_PLACE = 'Waiting for a free place…';

/** Whether a run has waited so long for its first event that others must be before it. */
export function useWaitsForPlace(isQueued: boolean): boolean {
  const [isLong, setIsLong] = useState(false);
  useEffect(() => {
    if (!isQueued) return;
    const timer = setTimeout(() => setIsLong(true), SOON_MS);
    return () => {
      clearTimeout(timer);
      setIsLong(false);
    };
  }, [isQueued]);
  return isLong;
}
