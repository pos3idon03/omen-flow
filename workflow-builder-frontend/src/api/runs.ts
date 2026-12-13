import apiClient, { getAuthHeaders, refusal } from './client';
import type { Attachment, StopOutcome } from '../types/execution';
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

export function subscribeRunEvents(
  runId: string,
  onEvent: (event: RunEvent, id?: string) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  const headers: Record<string, string> = getAuthHeaders();
  if (lastEventId) {
    headers['Last-Event-ID'] = lastEventId;
  }

  fetch(`${baseURL}/runs/${runId}/events`, {
    method: 'GET',
    headers,
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw await refusal(response, 'Event stream failed');
      const reader = response.body?.getReader();
      if (!reader) throw new Error('No readable stream');

      const decoder = new TextDecoder();
      let buffer = '';
      let id: string | undefined;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('id: ')) id = line.slice(4).trim();
          if (line.startsWith('data: ')) {
            try {
              onEvent(JSON.parse(line.slice(6)), id);
            } catch { /* skip non-JSON */ }
          }
        }
      }
      onDone();
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError(err);
    });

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
    const connection = subscribeRunEvents(
      runId,
      (event, id) => {
        if (controller.signal.aborted) return;
        if (id) seen = id;
        if (isLastEvent(event.type)) over = true;
        onEvent(event);
      },
      (err) => {
        const status = (err as Error & { status?: number }).status ?? 0;
        if (status >= 400 && status < 500) onError(err);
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
