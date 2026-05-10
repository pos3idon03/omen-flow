import apiClient, { getAuthHeaders } from './client';
import type { Attachment, SSEEvent } from '../types/execution';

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

export async function resumeRun(
  workflowId: string,
  threadId: string,
  input: string,
  attachments?: Attachment[],
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/resume', {
    workflow_id: workflowId,
    thread_id: threadId,
    input,
    attachments,
  });
  return data;
}

export async function getRunStatus(runId: string): Promise<RunStatusResponse> {
  const { data } = await apiClient.get<RunStatusResponse>(`/runs/${runId}/status`);
  return data;
}

export async function terminateRun(runId: string): Promise<{ terminated: boolean }> {
  const { data } = await apiClient.post(`/runs/${runId}/terminate`);
  return data;
}

const SSE_MAX_RECONNECT_ATTEMPTS = 5;
const SSE_RECONNECT_BASE_DELAY_MS = 2_000;

export function subscribeRunEvents(
  runId: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';
  let cursor = lastEventId || '';
  let reconnectAttempts = 0;

  function connect() {
    const headers: Record<string, string> = getAuthHeaders();
    if (cursor) {
      headers['Last-Event-ID'] = cursor;
    }

    fetch(`${baseURL}/runs/${runId}/events`, {
      method: 'GET',
      headers,
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Event stream failed: ${response.status}`);
        const reader = response.body?.getReader();
        if (!reader) throw new Error('No readable stream');

        reconnectAttempts = 0;
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';

          for (const line of lines) {
            if (line.startsWith('id: ')) {
              cursor = line.slice(4).trim();
            } else if (line.startsWith('data: ')) {
              try {
                onEvent(JSON.parse(line.slice(6)));
              } catch { /* skip non-JSON */ }
            }
          }
        }
        onDone();
      })
      .catch((err) => {
        if (err.name === 'AbortError') return;

        reconnectAttempts++;
        if (reconnectAttempts <= SSE_MAX_RECONNECT_ATTEMPTS && cursor) {
          const delay = SSE_RECONNECT_BASE_DELAY_MS * Math.pow(2, reconnectAttempts - 1);
          setTimeout(() => {
            if (!controller.signal.aborted) connect();
          }, delay);
        } else {
          onError(
            new Error(
              cursor
                ? 'Connection to the server was lost and could not be re-established. Please refresh and try again.'
                : `Event stream error: ${err.message}`,
            ),
          );
        }
      });
  }

  connect();
  return controller;
}
