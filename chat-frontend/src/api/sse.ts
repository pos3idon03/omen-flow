import { getAuthHeaders, refusal } from './client';
import { inOtherWords, isRefused } from '../utils/failedRequest';

export const API_URL: string = import.meta.env.VITE_API_URL || 'http://localhost:8000';

/** An error event, with the sentence that a refused request with its code gets. The server puts its own in either field. */
function worded<E>(event: E): E {
  const { type, code } = (event ?? {}) as { type?: string; code?: string };
  const text = type === 'error' ? inOtherWords(code) : undefined;
  return text ? { ...event, message: text, content: text } : event;
}

/** Calls `onEvent` for each event of the response, with the id that the server gave it. */
export async function readEvents<E>(response: Response, onEvent: (event: E, id?: string) => void): Promise<void> {
  const reader = response.body?.getReader();
  if (!reader) throw new Error('No readable stream');

  const decoder = new TextDecoder();
  let buffer = '';
  let id: string | undefined;

  while (true) {
    const { done, value } = await reader.read();
    if (done) return;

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

  fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: getAuthHeaders(),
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

/** One connection to a stream that the server keeps. It begins after the event `lastEventId`, or at the start. */
export function getEvents<E>(
  path: string,
  onEvent: (event: E, id?: string) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
): AbortController {
  const controller = new AbortController();
  const headers = getAuthHeaders();
  if (lastEventId) headers['Last-Event-ID'] = lastEventId;

  fetch(`${API_URL}${path}`, { method: 'GET', headers, signal: controller.signal })
    .then(async (response) => {
      if (!response.ok) throw await refusal(response, 'Event stream failed');
      await readEvents(response, onEvent);
      onDone();
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError(err);
    });

  return controller;
}

const MAX_RECONNECTS = 5;

interface Followed<E> {
  onEvent: (event: E) => void;
  /** The stream cannot be read any more. */
  onError: (err: Error) => void;
  /** The stream has ended. Without a last event nobody knows how. */
  onDone: () => void;
  isLast: (event: E) => boolean;
  lastEventId?: string;
  /** Says that the connection was lost for good. */
  lost?: string;
  /** Whether it only waits for a person now. That can take days, so it is never given up. */
  isWaiting?: () => boolean;
  retryMs?: number;
  onReconnect?: () => void;
}

/**
 * Shows a stream until its last event. The server closes a quiet one after a while, and a connection can
 * drop: then this connects again, a few times without an event between.
 */
export function followEvents<E>(path: string, followed: Followed<E>): AbortController {
  const { onEvent, onError, onDone, isLast, lost, isWaiting = () => false, retryMs = 2_000, onReconnect } = followed;
  const controller = new AbortController();
  let cursor = followed.lastEventId;
  let attempts = 0;
  let over = false;

  const again = (giveUp: () => void) => {
    if (controller.signal.aborted) return;
    if (over) onDone();
    else if (isWaiting()) setTimeout(reconnect, retryMs);
    else if (attempts === MAX_RECONNECTS) giveUp();
    else {
      setTimeout(reconnect, retryMs * 2 ** attempts);
      attempts += 1;
    }
  };

  function reconnect() {
    if (controller.signal.aborted) return;
    connect();
    onReconnect?.();
  }

  function connect() {
    const connection = getEvents<E>(
      path,
      (event, id) => {
        // Nothing follows a last event. What comes all the same would hide how it ended.
        if (controller.signal.aborted || over) return;
        attempts = 0;
        if (id) cursor = id;
        over = isLast(event);
        try {
          onEvent(event);
        } catch (err) {
          // A fault of the page. To read it again would not help.
          controller.abort();
          onError(err as Error);
        }
      },
      (err) => {
        if (isRefused(err) && !controller.signal.aborted) onError(err);
        else again(() => onError(new Error(lost)));
      },
      () => again(onDone),
      cursor,
    );
    controller.signal.addEventListener('abort', () => connection.abort(), { once: true });
  }

  connect();
  return controller;
}
