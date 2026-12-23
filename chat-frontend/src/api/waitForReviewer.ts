import { listApprovals } from './approvals';
import { followRun, getRunStatus, type RunEvent } from './runs';
import type { Connection } from './sse';
import { closedReason, isTimedOut } from '../utils/closedQuestion';
import type { Approval } from '../types/approval';

const CHECK_MS = 60_000;

/** The server keeps the events of a run for an hour after the last one. */
const KEPT_MS = 60 * 60_000;

/**
 * Whether a run that has no events still waits in the queue. Its status does not say it: `pending` is also
 * a run whose events are gone. But they cannot be gone within the first hour after it was asked for.
 */
export function isStillQueued(askedAt?: number): boolean {
  return askedAt != null && Date.now() - askedAt < KEPT_MS;
}

/**
 * What the list of approvals says: still open, answered, or not in it.
 * `expired`: answered, but the events of the run that went on are gone.
 * `timed_out` and `timed_out_gone`: the same two for a question whose deadline went by without an answer.
 */
export type ReviewState = 'waiting' | 'answered' | 'expired' | 'timed_out' | 'timed_out_gone' | 'missing';

interface ReviewerWatch {
  onEvent: (event: RunEvent) => void;
  onError: (err: Error) => void;
  /** The question was closed without an answer, and the stream did not say so. */
  onClosed: (reason: string) => void;
  onState: (state: ReviewState) => void;
  onConnection?: (connection: Connection) => void;
}

/**
 * Follows the run that goes on after a reviewer's answer. Not every closed question ends that stream,
 * so until its first event this also looks at the list of approvals, where the run's question has the
 * run's id. Abort the result to stop both.
 */
export function waitForReviewer(runId: string, watch: ReviewerWatch): AbortController {
  let waiting = true;

  const stateOf = async (row?: Approval): Promise<ReviewState> => {
    if (!row) return 'missing';
    if (row.status === 'pending') return 'waiting';
    const run = await getRunStatus(runId).catch(() => null);
    const isGone = run?.status === 'pending' && !isStillQueued(Date.parse(row.resolved_at ?? ''));
    if (isTimedOut(row)) return isGone ? 'timed_out_gone' : 'timed_out';
    return isGone ? 'expired' : 'answered';
  };

  const check = async () => {
    if (!waiting || document.hidden) return;
    const lists = await listApprovals().catch(() => null);
    if (!waiting || !lists) return;
    const row = [...lists.to_give, ...lists.to_receive, ...lists.done]
      .find((a) => a.id.replace(/-/g, '') === runId);
    if (row?.status === 'superseded') {
      controller.abort();
      watch.onClosed(closedReason(row));
    } else {
      const state = await stateOf(row);
      if (waiting) watch.onState(state);
    }
  };
  const look = () => void check();

  const controller = followRun(
    runId,
    (event) => {
      stopChecking();
      watch.onEvent(event);
    },
    (err) => {
      stopChecking();
      watch.onError(err);
    },
    undefined,
    look,
    watch.onConnection,
  );
  const timer = setInterval(look, CHECK_MS);
  document.addEventListener('visibilitychange', look);

  function stopChecking() {
    waiting = false;
    clearInterval(timer);
    document.removeEventListener('visibilitychange', look);
  }

  controller.signal.addEventListener('abort', stopChecking, { once: true });
  look();
  return controller;
}
