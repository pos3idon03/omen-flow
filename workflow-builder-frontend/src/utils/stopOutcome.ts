import type { StopOutcome } from '../types/execution';

interface AfterStop {
  /** The server has taken the stop. */
  requested: boolean;
  /** What becomes of a question that waits: it was stopped, nothing waits for it any more, or it stays. */
  question: 'stopped' | 'left' | 'stays';
}

const AFTER_STOP: Record<StopOutcome, AfterStop> = {
  ended: { requested: true, question: 'stopped' },
  not_yet: { requested: true, question: 'stays' },
  not_begun: { requested: true, question: 'stays' },
  over: { requested: false, question: 'left' },
  unknown: { requested: false, question: 'left' },
  nothing: { requested: false, question: 'stays' },
  failed: { requested: false, question: 'stays' },
};

export interface StopScreen {
  /** The waiting run has certainly ended. */
  onStopped: () => void;
  /** Nothing waits any more, but not because of this stop. */
  onLeave: (message: string) => void;
  onMessage: (message: string, failed: boolean) => void;
}

/**
 * Shows the answer to a stop. Returns false when there is nothing to show yet: the last event of a working
 * run says how it ended, and that can still be a question.
 */
export function showStop(
  { outcome, message }: { outcome: StopOutcome; message: string }, isWaiting: boolean, screen: StopScreen,
): boolean {
  const { requested, question } = AFTER_STOP[outcome] ?? AFTER_STOP.failed;
  if (!isWaiting && requested) return false;
  if (isWaiting && question === 'stopped') screen.onStopped();
  else if (isWaiting && question === 'left') screen.onLeave(message);
  else screen.onMessage(message || 'Nothing was stopped.', !requested);
  return true;
}
