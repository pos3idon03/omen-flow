import { inOtherWords } from './failedRequest';

/**
 * Turns FastAPI / generic API error bodies into a single user-visible string.
 * FastAPI validation uses detail: [{ loc, msg, type }, ...] which must not be
 * passed raw into Error() (coerces to [object Object]).
 */
export function formatApiErrorMessage(data: unknown): string | null {
  if (!data || typeof data !== 'object') return null;
  const d = data as Record<string, unknown>;

  const known = inOtherWords(d.code);
  if (known) return known;

  const detail = d.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;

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
