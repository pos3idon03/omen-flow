import { getAuthHeaders, refusal } from './client';

export const API_URL: string = import.meta.env.VITE_API_URL || 'http://localhost:8000';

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
        event = JSON.parse(line.slice(6));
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
