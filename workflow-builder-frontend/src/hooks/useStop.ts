import { useCallback, useRef, useState } from 'react';
import type { StopOutcome } from '../types/execution';
import { showStop, type StopScreen } from '../utils/stopOutcome';

interface StopButtonScreen extends StopScreen {
  /** Whether the run only waits for a reviewer at this moment. */
  isWaiting: () => boolean;
}

/**
 * The state of a Stop button. The last event of a run often arrives before the answer to the stop:
 * call `settle` when a run asks a question, and `reset` when it ends or starts, so that a late
 * answer does not touch the next run.
 */
export function useStop(screen: StopButtonScreen) {
  const [stopping, setStopping] = useState(false);
  const screenRef = useRef(screen);
  screenRef.current = screen;
  const latest = useRef(0);

  const settle = useCallback(() => setStopping(false), []);

  const reset = useCallback(() => {
    latest.current += 1;
    setStopping(false);
  }, []);

  /** The person pressed Stop, but the run has no id yet. */
  const begin = useCallback(() => setStopping(true), []);

  const stop = useCallback(async (request: () => Promise<{ outcome: StopOutcome; message: string }>) => {
    latest.current += 1;
    const mine = latest.current;
    setStopping(true);
    try {
      const answer = await request();
      if (mine !== latest.current) return;
      const { current } = screenRef;
      if (!showStop(answer, current.isWaiting(), current)) return;
    } catch (err) {
      if (mine !== latest.current) return;
      screenRef.current.onMessage((err as Error).message, true);
    }
    setStopping(false);
  }, []);

  return { stopping, begin, stop, settle, reset };
}
