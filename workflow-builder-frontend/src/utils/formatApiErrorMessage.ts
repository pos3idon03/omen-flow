import { CONVERSATION_GONE } from './failedRequest';

/**
 * Answers of the server that do not say what to do. The first two it also gives for what exists and is
 * somebody else's, or is from before it stored whose it is.
 */
const IN_OTHER_WORDS: Record<string, string> = {
  'Conversation not found': CONVERSATION_GONE,
  'Run not found': 'How this went on cannot be shown: the server does not know this run as yours.',
  'Not allowed to use this agent': 'You may not use this agent. Ask an administrator for access, or choose another agent.',
};

/**
 * Turns FastAPI / generic API error bodies into a single user-visible string.
 * FastAPI validation uses detail: [{ loc, msg, type }, ...] which must not be
 * passed raw into Error() (coerces to [object Object]).
 */
export function formatApiErrorMessage(data: unknown): string | null {
  if (!data || typeof data !== 'object') return null;
  const d = data as Record<string, unknown>;

  const detail = d.detail;
  if (typeof detail === 'string' && detail.trim()) return IN_OTHER_WORDS[detail] ?? detail;

  if (Array.isArray(detail)) {
    const parts = detail.map((item) => {
      if (typeof item === 'string') return item;
      if (item && typeof item === 'object') {
        const o = item as Record<string, unknown>;
        if (typeof o.msg === 'string') {
          const loc = Array.isArray(o.loc)
            ? o.loc
                .filter((x) => x !== 'body' && typeof x === 'string')
                .join('.')
            : '';
          return loc ? `${loc}: ${o.msg}` : o.msg;
        }
      }
      try {
        return JSON.stringify(item);
      } catch {
        return String(item);
      }
    });
    const joined = parts.filter(Boolean).join('; ');
    return joined || null;
  }

  if (detail && typeof detail === 'object') {
    const o = detail as Record<string, unknown>;
    if (typeof o.msg === 'string') return o.msg;
    try {
      return JSON.stringify(detail);
    } catch {
      return null;
    }
  }

  const msg = d.message;
  if (typeof msg === 'string' && msg.trim()) return msg;
  if (msg && typeof msg === 'object') {
    try {
      return JSON.stringify(msg);
    } catch {
      return null;
    }
  }

  return null;
}
