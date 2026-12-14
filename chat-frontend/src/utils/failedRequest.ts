const NO_REPLY = new Set(['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT']);

const statusOf = (err: unknown) => (err as { status?: number } | null)?.status ?? 0;
const codeOf = (err: unknown) => (err as { code?: string } | null)?.code ?? '';

/** Whether the server has refused, so that asking again would not help. */
export function isRefused(err: unknown): boolean {
  return statusOf(err) >= 400 && statusOf(err) < 500;
}

/** Whether no reply came, so that nobody here knows if the server has received the request. */
export function isLost(err: unknown): boolean {
  if (statusOf(err)) return statusOf(err) === 502 || statusOf(err) === 504;
  // `fetch` fails with a TypeError.
  return err instanceof TypeError || NO_REPLY.has(codeOf(err));
}

/** Whether the server has answered the request itself with an error, so that it has not taken what was sent. */
export function isNotTaken(err: unknown): boolean {
  return statusOf(err) >= 400 && !isLost(err);
}

export const CONVERSATION_GONE = 'This conversation cannot be continued: the server does not know it as yours.';

/**
 * Codes of the server whose own sentence does not say what to do. The first two it also gives for what exists
 * and is somebody else's, or is from before it stored whose it is.
 */
const IN_OTHER_WORDS = new Map([
  ['conversation_not_found', CONVERSATION_GONE],
  ['run_not_found', 'How this went on cannot be shown: the server does not know this run as yours.'],
  ['agent_not_allowed', 'You may not use this agent. Ask an administrator for access, or choose another agent.'],
]);

/** What to say about a refusal with this code. Undefined when the server's sentence says it already. */
export function inOtherWords(code: unknown): string | undefined {
  return typeof code === 'string' ? IN_OTHER_WORDS.get(code) : undefined;
}

/** Whether the server has refused the conversation itself, so that only a new one can go on. */
export function isConversationGone(err: unknown): boolean {
  return codeOf(err) === 'conversation_not_found';
}

/** The refusals before anything was done. An event of a stream has only the code, and no status. */
const TURNED_AWAY = new Set([
  'conversation_not_found', 'conversation_owner_unknown', 'agent_not_allowed', 'rights_not_checked',
]);

/** Whether the server cannot do this now, not for this person or not in this form: what was sent can be sent again. */
export function isTurnedAway(err: unknown): boolean {
  return [401, 403, 422, 503].includes(statusOf(err)) || TURNED_AWAY.has(codeOf(err));
}

export const NO_LAST_EVENT =
  'The connection ended before the server said how this ended. It may still be at work, or partly done.';

export const LOST_REQUEST =
  'The connection was lost. The server may have received this and may still be at work on it, so check before you send it again.';
