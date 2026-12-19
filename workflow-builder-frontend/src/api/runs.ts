import apiClient from './client';
import { followEvents, type Connection } from './sse';
import type { Attachment, StopOutcome } from '../types/execution';
import { isLastEvent, type questionOf } from '../utils/runQuestions';

export type RunEvent = { type: string; [key: string]: unknown };

export interface StartRunResponse {
  run_id: string;
  thread_id: string;
  status: string;
  /** Of a run of the planner, which has no thread. */
  conversation_id?: string | null;
}

export interface RunStatusResponse {
  run_id: string;
  status: string;
  last_event_id?: string;
  last_event?: Record<string, unknown>;
}

/** `requestId` names one press: a second request with it gets the run of the first. */
export async function startRun(
  workflowId: string,
  message: string,
  threadId?: string,
  attachments?: Attachment[],
  requestId?: string,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/start', {
    workflow_id: workflowId,
    message,
    thread_id: threadId,
    attachments,
    request_id: requestId,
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
  requestId?: string,
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/runs/resume', {
    workflow_id: workflowId,
    thread_id: threadId,
    input,
    attachments,
    interrupt_id: interruptId,
    request_id: requestId,
  });
  return data;
}

/** Gives up on a request for a run. All null: it never starts. Otherwise the run that it had started already. */
export async function withdrawRequest(requestId: string): Promise<{
  run_id: string | null; thread_id: string | null; conversation_id: string | null;
}> {
  const { data } = await apiClient.post(`/runs/requests/${requestId}/withdraw`);
  return data;
}

/** The latest run that this person has started from the dialog of a workflow. */
export interface LatestRun {
  run_id: string;
  thread_id: string;
  is_running: boolean;
  is_waiting: boolean;
  /** As the `interrupt` event had it. Null unless it waits. */
  open_question: Parameters<typeof questionOf>[0] | null;
  message: string | null;
  response: string | null;
  error: string | null;
  started_at: string | null;
}

export async function getLatestRun(workflowId: string): Promise<LatestRun | null> {
  const { data } = await apiClient.get<LatestRun | null>(`/workflows/${workflowId}/my-latest-run`);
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
export function followRun(
  runId: string,
  onEvent: (event: RunEvent) => void,
  onError: (err: Error) => void,
  retryMs = 3000,
  onReconnect?: () => void,
  onConnection?: (connection: Connection) => void,
): AbortController {
  return followEvents<RunEvent>(`/runs/${runId}/events`, {
    onEvent,
    onError,
    onDone: () => {},
    isLast: (event) => isLastEvent(event.type),
    retryMs,
    onReconnect,
    onConnection,
  });
}
