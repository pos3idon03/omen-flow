import { isRefused } from './failedRequest';

/**
 * Whether the server has taken nothing of what was sent, so that it can be sent again. It says so itself, in an event
 * too. A request that it did not even read, for example without a sign-in, has only the status.
 */
export function tookNothing(err: unknown): boolean {
  return (err as { refused?: boolean } | null)?.refused === true || isRefused(err);
}
