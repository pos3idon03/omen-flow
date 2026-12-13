const NO_REPLY = new Set(['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT']);

const statusOf = (err: unknown) => (err as { status?: number } | null)?.status ?? 0;

/** Whether the server has refused, so that asking again would not help. */
export function isRefused(err: unknown): boolean {
  return statusOf(err) >= 400 && statusOf(err) < 500;
}

/** Whether no reply came, so that nobody here knows if the server has received the request. */
export function isLost(err: unknown): boolean {
  if (statusOf(err)) return statusOf(err) === 502 || statusOf(err) === 504;
  // `fetch` fails with a TypeError.
  return err instanceof TypeError || NO_REPLY.has((err as { code?: string } | null)?.code ?? '');
}

/** Whether the server has answered the request itself with an error, so that it has not taken what was sent. */
export function isNotTaken(err: unknown): boolean {
  return statusOf(err) >= 400 && !isLost(err);
}

export const CONVERSATION_GONE = 'This conversation cannot be continued: the server does not know it as yours.';

/** Whether the server has refused the conversation itself, so that only a new one can go on. */
export function isConversationGone(err: unknown): boolean {
  return statusOf(err) === 404 && (err as { message?: string }).message === CONVERSATION_GONE;
}

/** Whether the server cannot do this now, or not for this person: what was sent can be sent again. */
export function isTurnedAway(err: unknown): boolean {
  return [403, 503].includes(statusOf(err)) || isConversationGone(err);
}

export const NO_LAST_EVENT =
  'The connection ended before the server said how this ended. It may still be at work, or partly done.';

export const LOST_REQUEST =
  'The connection was lost. The server may have received this and may still be at work on it, so check before you send it again.';
