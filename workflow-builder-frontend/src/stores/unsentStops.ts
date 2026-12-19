import { create } from 'zustand';
import { untilReached } from '../api/untilReached';
import type { StopOutcome } from '../types/execution';
import { LOST_REQUEST, mayHaveBegun } from '../utils/failedRequest';
import { useAuthStore } from './authStore';

/** So long a stop may take before the person is told that the work may still go on. */
const SOON_MS = 2000;

export interface StopAnswer {
  outcome: StopOutcome;
  message: string;
}

interface UnsentStops {
  /** How many stops the server has not answered for a while. */
  waiting: number;
  /** Why a stop did nothing whose page is gone, so that only the whole app can say it. */
  failure: string;
}

/** Only in memory: a page that is closed has no stops to send. */
export const useUnsentStops = create<UnsentStops>(() => ({ waiting: 0, failure: '' }));

const { setState } = useUnsentStops;
const count = (change: number) => setState((s) => ({ waiting: s.waiting + change }));

export const reportStop = (failure: string) => setState({ failure });

/**
 * Sends a stop until the server answers it, also when the page that asked for it is gone. Throws what the server
 * refuses. Null when the person has signed out, or when `isWanted` says that it is not for this moment any more.
 */
export async function sendStop<T>(request: () => Promise<T>, isWanted: () => boolean = () => true): Promise<T | null> {
  const person = useAuthStore.getState().user?.id;
  let isShown = false;
  const timer = setTimeout(() => {
    isShown = true;
    count(1);
  }, SOON_MS);
  try {
    return await untilReached(request, () => useAuthStore.getState().user?.id === person && isWanted());
  } finally {
    clearTimeout(timer);
    if (isShown) count(-1);
  }
}

/** Stops a run that was asked for, as soon as the server has said which one it is. Null when none has begun. */
export async function stopAsked(
  asked: Promise<{ run_id: string } | null> | undefined, terminate: (runId: string) => Promise<StopAnswer>,
): Promise<StopAnswer | null> {
  let runId: string | undefined;
  return sendStop(async () => {
    try {
      runId ??= (await asked)?.run_id;
    } catch (err) {
      // The server has the request, or refuses to say: a second try would hear the same.
      if (mayHaveBegun(err)) throw Object.assign(new Error(LOST_REQUEST), { status: 409 });
    }
    return runId ? terminate(runId) : null;
  });
}

/** For a stop that no screen waits for: only what went wrong is told. */
export async function stopBehind(stop: Promise<StopAnswer | null | void>): Promise<void> {
  try {
    const answer = await stop;
    if (answer?.outcome === 'failed') reportStop(answer.message);
  } catch (err) {
    reportStop((err as Error).message);
  }
}
