import apiClient from './client';
import { followEvents } from './sse';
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

/** Shows a run that is at work. `onDone` is called when the stream ends, `onError` when it cannot be read any more. */
export function subscribeRunEvents(
  runId: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  lastEventId?: string,
): AbortController {
  return followEvents<SSEEvent>(`/runs/${runId}/events`, {
    onEvent,
    onError,
    onDone,
    isLast: (event) => isLastEvent(event.type),
    lastEventId,
    lost: 'The connection to the server was lost. This may still be at work: reload the page to see how it goes on.',
  });
}

/**
 * Shows a run until its last event, also when that is hours away: a reviewer may
 * answer tomorrow, and servers and proxies close a quiet connection before that.
 * `onError` is called when the server refuses or the page fails, `onReconnect` each time it connects again.
 */
export function followRun(
  runId: string,
  onEvent: (event: RunEvent) => void,
  onError: (err: Error) => void,
  retryMs = 3000,
  onReconnect?: () => void,
): AbortController {
  return followEvents<RunEvent>(`/runs/${runId}/events`, {
    onEvent,
    onError,
    onDone: () => {},
    isLast: (event) => isLastEvent(event.type),
    isWaiting: () => true,
    retryMs,
    onReconnect,
  });
}
