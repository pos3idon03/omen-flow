import apiClient from './client';
import type { SavedIn, StartRunResponse } from './runs';
import type { Attachment, UploadResponse, TerminateResponse } from '../types/execution';

/** What a person said about a workflow that was proposed, for another search. */
export interface RoutingContext {
  prior_suggested_workflow_id?: string;
  prior_suggested_workflow_name?: string;
  clarification_notes?: string;
}

/** Searches the workflow for a message, on a run. With a job position that workflow goes on in the same run. */
export async function startRoute(
  message: string,
  attachments: Attachment[] | undefined,
  savedIn: SavedIn,
  options: { llm_config_id?: string; job_position_id?: string; routing_context?: RoutingContext } = {},
): Promise<StartRunResponse> {
  const { data } = await apiClient.post<StartRunResponse>('/chat/route/start', {
    message, attachments: attachments ?? [], ...options, ...savedIn,
  });
  return data;
}

export async function uploadAttachment(
  file: File,
): Promise<UploadResponse> {
  const form = new FormData();
  form.append('file', file);
  const { data } = await apiClient.post<UploadResponse>('/attachments/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function terminateThread(threadId: string): Promise<TerminateResponse> {
  const { data } = await apiClient.post(`/threads/${threadId}/terminate`);
  return data;
}

export async function generateChatTitle(
  query: string,
  jobPositionId?: string,
  workflowId?: string,
): Promise<string> {
  const { data } = await apiClient.post<{ title: string }>(
    '/chat/generate-title',
    {
      query,
      job_position_id: jobPositionId,
      workflow_id: workflowId,
    },
  );
  return data.title;
}
