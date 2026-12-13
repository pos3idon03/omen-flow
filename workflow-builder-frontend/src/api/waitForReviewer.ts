import { listApprovals } from './approvals';
import { followRun, type RunEvent } from './runs';
import { closedReason } from '../utils/closedQuestion';

const CHECK_MS = 60_000;

/** What the list of approvals says: still open, answered a moment ago, or not in it. */
export type ReviewState = 'waiting' | 'answered' | 'missing';

interface ReviewerWatch {
  onEvent: (event: RunEvent) => void;
  onError: (err: Error) => void;
  /** The question was closed without an answer, and the stream did not say so. */
  onClosed: (reason: string) => void;
  onState: (state: ReviewState) => void;
}

/**
 * Follows the run that goes on after a reviewer's answer. Not every closed question ends that stream,
 * so until its first event this also looks at the list of approvals, where the run's question has the
 * run's id. Abort the result to stop both.
 */
export function waitForReviewer(runId: string, watch: ReviewerWatch): AbortController {
  let waiting = true;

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
      watch.onState(!row ? 'missing' : row.status === 'pending' ? 'waiting' : 'answered');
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
