import { withdrawRequest, type StartRunResponse } from './runs';
import { beforeRetry } from './sse';
import { isLost, isRefused, mayHaveBegun } from '../utils/failedRequest';
import { newRequestId } from '../utils/requestId';

const NOT_RECEIVED = 'The connection was lost before the server received this, so nothing was started. Please send it again.';
const NOT_STARTED = 'The server had a problem, so nothing was started. Please send it again.';

/**
 * Asks for a run, once: it can do things that must not be done twice. When no reply comes, or the server failed
 * and does not know whether it has begun, the request is withdrawn as soon as the server can be reached. That names the run if it had begun, and otherwise it never begins.
 * Null when nobody wants to know any more. The run of a plan has no `thread_id`.
 */
export async function askForRun(
  request: (requestId: string) => Promise<{ run_id: string }>, isWanted: () => boolean, onLost: () => void,
): Promise<Omit<StartRunResponse, 'status'> | null> {
  const requestId = newRequestId();
  let lost: unknown;
  try {
    return (await request(requestId)) as StartRunResponse;
  } catch (err) {
    if (!mayHaveBegun(err)) throw err;
    lost = err;
  }
  if (isWanted()) onLost();
  for (let tries = 0; isWanted(); tries += 1) {
    try {
      const taken = await withdrawRequest(requestId);
      if (taken.run_id) return taken as StartRunResponse;
      throw Object.assign(new Error(isLost(lost) ? NOT_RECEIVED : NOT_STARTED), { status: 409, code: 'request_withdrawn' });
    } catch (err) {
      const { status, code } = err as { status?: number; code?: string };
      if (code === 'request_withdrawn') throw err;
      // A token that could not be renewed is no refusal: when the sign-in is over, the page goes away.
      if (isRefused(err) && status !== 401) throw lost;
    }
    await beforeRetry(tries);
  }
  return null;
}
