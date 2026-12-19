import { fetchSignedIn, refusal } from './client';
import { signInEnds } from '../stores/signIn';
import { inOtherWords, isRefused } from '../utils/failedRequest';

export const API_URL: string = import.meta.env.VITE_API_URL || '/api';

/** An error event, with the sentence that a refused request with its code gets. The server puts its own in either field. */
function worded<E>(event: E): E {
  const { type, code } = (event ?? {}) as { type?: string; code?: string };
  const text = type === 'error' ? inOtherWords(code) : undefined;
  return text ? { ...event, message: text, content: text } : event;
}

/** Calls `onEvent` for each event of the response, with the id that the server gave it, and `onAlive` for whatever comes. */
export async function readEvents<E>(
  response: Response, onEvent: (event: E, id?: string) => void, onAlive?: () => void,
): Promise<void> {
  const reader = response.body?.getReader();
  if (!reader) throw new Error('No readable stream');

  const decoder = new TextDecoder();
  let buffer = '';
  let id: string | undefined;

  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    onAlive?.();

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    for (const line of lines) {
      if (line.startsWith('id: ')) id = line.slice(4).trim();
      if (!line.startsWith('data: ')) continue;
      let event: E;
      try {
        event = worded(JSON.parse(line.slice(6)));
      } catch {
        continue;
      }
      onEvent(event, id);
    }
  }
}

/** Sends a request that is answered with events. `onError` gets a refusal with its sentence, code and question. */
export function streamPost<E>(
  path: string,
  body: Record<string, unknown>,
  onEvent: (event: E) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  fallback = 'Stream failed',
): AbortController {
  const controller = new AbortController();

  fetchSignedIn(`${API_URL}${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw await refusal(response, fallback);
      await readEvents<E>(response, (event) => onEvent(event));
      onDone();
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError(err);
    });

  return controller;
}

const RETRY_MS = 2_000;
const MAX_RETRY_MS = 30_000;
/** The server sends a sign of life every 15 seconds. Without one the connection is dead, also when the browser does not say so. */
const SILENCE_MS = 45_000;

/** Calls `act` each time the connection is back or the page is seen again. Returns what ends that. */
export function onReturn(act: () => void): () => void {
  const look = () => {
    if (!document.hidden) act();
  };
  window.addEventListener('online', act);
  document.addEventListener('visibilitychange', look);
  return () => {
    window.removeEventListener('online', act);
    document.removeEventListener('visibilitychange', look);
  };
}

/** The pause before the next try: longer each time, and over at once when the connection or the page is back. */
export function beforeRetry(tries: number, retryMs = RETRY_MS): Promise<void> {
  return new Promise((resolve) => {
    const end = () => {
      clearTimeout(timer);
      stop();
      resolve();
    };
    const timer = setTimeout(end, Math.min(retryMs * 2 ** tries, MAX_RETRY_MS));
    const stop = onReturn(end);
  });
}

export type Connection = 'open' | 'reconnecting' | 'offline';

interface Followed<E> {
  /** With the id that the server gave it: it begins with the time of the event. */
  onEvent: (event: E, id?: string) => void;
  /** The stream cannot be read any more. */
  onError: (err: Error) => void;
  /** Its last event has come. */
  onDone: () => void;
  isLast: (event: E) => boolean;
  lastEventId?: string;
  retryMs?: number;
  onReconnect?: () => void;
  /** Each time it is open, and each time it was lost. */
  onConnection?: (connection: Connection) => void;
}

/**
 * Shows a stream until its last event, whatever happens to the connection: the server closes a quiet one after
 * a while, and phones and networks drop it. Each new connection begins after the last event that was read.
 */
export function followEvents<E>(path: string, followed: Followed<E>): AbortController {
  const { onEvent, onError, onDone, isLast, retryMs, onReconnect, onConnection } = followed;
  const controller = new AbortController();
  const { signal } = controller;
  let cursor = followed.lastEventId;
  let tries = 0;
  let over = false;

  /** Reads one connection to its end. Returns why it was lost, or that it was cut here to open a new one. */
  const read = async (): Promise<Error | 'cut' | null> => {
    const connection = new AbortController();
    const cut = () => connection.abort();
    let silence = setTimeout(cut, SILENCE_MS);
    const stop = onReturn(cut);
    // The open connection only falls silent then. A new one fails at once, so the page can say it.
    window.addEventListener('offline', cut);
    signal.addEventListener('abort', cut);
    try {
      const headers: Record<string, string> = cursor ? { 'Last-Event-ID': cursor } : {};
      const response = await fetchSignedIn(`${API_URL}${path}`, { method: 'GET', headers, signal: connection.signal });
      if (!response.ok) throw await refusal(response, 'Event stream failed');
      if (signal.aborted) return null;
      onConnection?.('open');
      await readEvents<E>(response, (event, id) => {
        // Nothing follows a last event. What comes all the same would hide how it ended.
        if (signal.aborted || over) return;
        tries = 0;
        if (id) cursor = id;
        over = isLast(event);
        try {
          onEvent(event, id);
        } catch (err) {
          // A fault of the page. To read it again would not help.
          controller.abort();
          onError(err as Error);
        }
      }, () => {
        clearTimeout(silence);
        silence = setTimeout(cut, SILENCE_MS);
      });
      return null;
    } catch (err) {
      return connection.signal.aborted ? 'cut' : (err as Error);
    } finally {
      clearTimeout(silence);
      stop();
      window.removeEventListener('offline', cut);
      signal.removeEventListener('abort', cut);
    }
  };

  const follow = async () => {
    for (;;) {
      const end = await read();
      if (signal.aborted) return;
      if (over) return onDone();
      if (end !== 'cut') {
        // A token that could not be renewed is no refusal while the sign-in lasts.
        const isFinal = isRefused(end) && ((end as { status?: number }).status !== 401 || signInEnds());
        if (end && isFinal) return onError(end);
        if (end) onConnection?.(navigator.onLine ? 'reconnecting' : 'offline');
        await beforeRetry(tries, retryMs);
        tries += 1;
        if (signal.aborted) return;
      }
      onReconnect?.();
    }
  };

  void follow();
  return controller;
}
