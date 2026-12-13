import apiClient, { getAuthHeaders, refusal } from './client';
import { API_URL, readEvents } from './sse';
import type { Attachment, SSEEvent, StopOutcome } from '../types/execution';
import { isLastEvent } from '../utils/runQuestions';

export type RunEvent = { type: string; [key: string]: unknown };

export interface StartRunResponse {
  run_id: string;
  thread_id: string;
  status: string;
}

export interface RunStatusResponse {
  run_id: string;
  status: string;
  last_event_id?: string;
  last_event?: Record<string, unknown>;
}

export async function startRun(
  workflowId: string,
  message: string,
  threadId?: string,
  attachments?: Attachment[],
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/start', {
    workflow_id: workflowId,
    message,
    thread_id: threadId,
    attachments,
  });
  return data;
}

/** Answers the question `interruptId`, which a run asked in the chat. The rest is on a new run. */
export async function resumeRun(
  workflowId: string,
  threadId: string,
  input: string,
  attachments?: Attachment[],
  interruptId?: string,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/resume', {
    workflow_id: workflowId,
    thread_id: threadId,
    input,
    attachments,
    interrupt_id: interruptId,
  });
  return data;
}

export async function getRunStatus(runId: string): Promise<RunStatusResponse> {
  const { data } = await apiClient.get<RunStatusResponse>(`/runs/${runId}/status`);
  return data;
}

export async function terminateRun(
  runId: string,
): Promise<{ terminated: boolean; outcome: StopOutcome; message: string }> {
  const { data } = await apiClient.post(`/runs/${runId}/terminate`);
  return data;
}

/** One connection to the events of a run. */
function connectToRun(
  runId: string,
  onEvent: (event: RunEvent, id?: string) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
): AbortController {
  const controller = new AbortController();
  const headers = getAuthHeaders();
  if (lastEventId) headers['Last-Event-ID'] = lastEventId;

  fetch(`${API_URL}/runs/${runId}/events`, { method: 'GET', headers, signal: controller.signal })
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

/** Whether the server has refused, so that asking again would not help. */
function isRefused(err: Error): boolean {
  const status = (err as Error & { status?: number }).status ?? 0;
  return status >= 400 && status < 500;
}

const SSE_MAX_RECONNECT_ATTEMPTS = 5;
const SSE_RECONNECT_BASE_DELAY_MS = 2_000;

/** Shows a run that is at work. `onDone` is called when the stream ends, `onError` when it cannot be read any more. */
export function subscribeRunEvents(
  runId: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
): AbortController {
  const controller = new AbortController();
  let cursor = lastEventId || '';
  let attempts = 0;

  const connect = () => {
    if (controller.signal.aborted) return;
    const connection = connectToRun(
      runId,
      (event, id) => {
        if (controller.signal.aborted) return;
        attempts = 0;
        if (id) cursor = id;
        onEvent(event as unknown as SSEEvent);
      },
      (err) => {
        attempts++;
        if (isRefused(err)) onError(err);
        else if (!cursor) onError(new Error(`Event stream error: ${err.message}`));
        else if (attempts > SSE_MAX_RECONNECT_ATTEMPTS) {
          onError(new Error(
            'The connection to the server was lost. This may still be at work: reload the page to see how it goes on.',
          ));
        } else setTimeout(connect, SSE_RECONNECT_BASE_DELAY_MS * 2 ** (attempts - 1));
      },
      () => {
        if (!controller.signal.aborted) onDone();
      },
      cursor,
    );
    controller.signal.addEventListener('abort', () => connection.abort(), { once: true });
  };

  connect();
  return controller;
}

/**
 * Shows a run until its last event, also when that is hours away: a reviewer may
 * answer tomorrow, and servers and proxies close a quiet connection before that.
 * `onError` is called only when the server refuses, `onReconnect` each time it connects again.
 */
export function followRun(
  runId: string,
  onEvent: (event: RunEvent) => void,
  onError: (err: Error) => void,
  retryMs = 3000,
  onReconnect?: () => void,
): AbortController {
  const controller = new AbortController();
  let seen: string | undefined;
  let over = false;

  const connect = () => {
    if (controller.signal.aborted || over) return;
    const again = () => setTimeout(() => {
      if (controller.signal.aborted || over) return;
      connect();
      onReconnect?.();
    }, retryMs);
    const connection = connectToRun(
      runId,
      (event, id) => {
        if (controller.signal.aborted) return;
        if (id) seen = id;
        if (isLastEvent(event.type)) over = true;
        onEvent(event);
      },
      (err) => {
        if (isRefused(err)) onError(err);
        else again();
      },
      again,
      seen,
    );
    controller.signal.addEventListener('abort', () => connection.abort(), { once: true });
  };

  connect();
  return controller;
}
