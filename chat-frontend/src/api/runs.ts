import apiClient from './client';
import { followEvents, type Connection } from './sse';
import type { Attachment, StopOutcome } from '../types/execution';
import { isLastEvent } from '../utils/runQuestions';

export type RunEvent = { type: string; [key: string]: unknown };

export interface StartRunResponse {
  run_id: string;
  thread_id: string;
  status: string;
  /** The row of the conversation in which the server keeps the turn. */
  message_id?: string;
}

/** Where the server keeps a turn. Without a `message_id` it makes a new row. One `request_id` starts one run at most. */
export interface SavedIn {
  conversation_id?: string;
  message_id?: string;
  request_id?: string;
}

/** What a request had started. All is null when that is nothing: then it never will. */
export interface WithdrawnRequest {
  run_id: string | null;
  thread_id: string | null;
  message_id: string | null;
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
  savedIn?: SavedIn,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/start', {
    workflow_id: workflowId,
    message,
    thread_id: threadId,
    attachments,
    ...savedIn,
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
  savedIn?: SavedIn,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/resume', {
    workflow_id: workflowId,
    thread_id: threadId,
    input,
    attachments,
    interrupt_id: interruptId,
    ...savedIn,
  });
  return data;
}

/** Gives up on a request whose reply was lost, or learns which run it has started. */
export async function withdrawRequest(requestId: string): Promise<WithdrawnRequest> {
  const { data } = await apiClient.post<WithdrawnRequest>(`/runs/requests/${requestId}/withdraw`);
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

/**
 * Shows a run until its last event, also when that is hours away: a reviewer may
 * answer tomorrow, and servers and proxies close a quiet connection before that.
 * `onError` is called when the server refuses or the page fails, `onReconnect` each time it connects again.
 */
export function followRun<E extends { type: string } = RunEvent>(
  runId: string,
  onEvent: (event: E) => void,
  onError: (err: Error) => void,
  retryMs = 3000,
  onReconnect?: () => void,
  onConnection?: (connection: Connection) => void,
): AbortController {
  return followEvents<E>(`/runs/${runId}/events`, {
    onEvent,
    onError,
    onDone: () => {},
    isLast: (event) => isLastEvent(event.type),
    retryMs,
    onReconnect,
    onConnection,
  });
}
