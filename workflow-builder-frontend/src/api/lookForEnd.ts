import { getRunStatus } from './runs';
import type { Connection } from './sse';
import { untilReached } from './untilReached';
import { isStillQueued } from './waitForReviewer';
import { isLastEvent } from '../utils/runQuestions';

/**
 * Finds out that a run has ended while nobody was connected and that the server has let its events go: then its
 * stream says nothing at all. Give it each event and each connection of the run. `askedAt` is when the run was
 * asked for. Without it, a run that has not said anything yet is not looked for.
 */
export function lookForEnd(runId: string, onGone: () => void, askedAt?: number) {
  let hasBegun = false;
  let hasConnected = false;
  let isOver = false;

  const look = async (signal: AbortSignal) => {
    const run = await untilReached(() => getRunStatus(runId), () => !isOver && !signal.aborted).catch(() => null);
    // `pending`: there are no events. Before the first one it can still wait in the queue.
    if (run?.status !== 'pending' || !(hasBegun || (askedAt && !isStillQueued(askedAt)))) return;
    isOver = true;
    onGone();
  };

  return {
    onEvent: (type: string) => {
      hasBegun = true;
      isOver = isLastEvent(type);
    },
    onConnection: (connection: Connection, signal: AbortSignal) => {
      if (connection === 'open' && hasConnected) void look(signal);
      if (connection === 'open') hasConnected = true;
    },
  };
}
