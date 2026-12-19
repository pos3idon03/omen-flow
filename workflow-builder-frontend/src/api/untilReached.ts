import { beforeRetry } from './sse';
import { isRefused } from '../utils/failedRequest';

/** Asks until the server can be reached. Null when nobody waits for it any more. */
export async function untilReached<T>(ask: () => Promise<T>, isWanted: () => boolean): Promise<T | null> {
  for (let tries = 0; isWanted(); tries += 1) {
    try {
      const answer = await ask();
      return isWanted() ? answer : null;
    } catch (err) {
      // A token that could not be renewed is no refusal: when the sign-in is over, nobody waits here.
      if (isRefused(err) && (err as { status?: number }).status !== 401) throw err;
    }
    await beforeRetry(tries);
  }
  return null;
}
