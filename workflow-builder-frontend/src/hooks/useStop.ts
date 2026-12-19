import { useCallback, useEffect, useRef, useState } from 'react';
import { stopBehind, type StopAnswer } from '../stores/unsentStops';
import { showStop, type StopScreen } from '../utils/stopOutcome';

interface StopButtonScreen extends StopScreen {
  /** Whether the run only waits for a reviewer at this moment. */
  isWaiting: () => boolean;
}

/**
 * The state of a Stop button. The last event of a run often arrives before the answer to the stop:
 * call `settle` when a run asks a question, and `reset` when it ends or starts, so that a late
 * answer does not touch the next run. What goes wrong with a stop after that, or after its page is gone, the whole
 * app says.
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

  useEffect(() => () => {
    latest.current += 1;
  }, []);

  /** `request` gives null when there was nothing to stop. */
  const stop = useCallback(async (request: () => Promise<StopAnswer | null>) => {
    latest.current += 1;
    const mine = latest.current;
    setStopping(true);
    const asked = request();
    try {
      const answer = await asked;
      if (mine !== latest.current) return void stopBehind(asked);
      const { current } = screenRef;
      if (answer && !showStop(answer, current.isWaiting(), current)) return;
    } catch (err) {
      if (mine !== latest.current) return void stopBehind(asked);
      screenRef.current.onMessage((err as Error).message, true);
    }
    setStopping(false);
  }, []);

  return { stopping, stop, settle, reset };
}
