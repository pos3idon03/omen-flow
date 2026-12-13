import apiClient from './client';
import type { UploadResponse, TerminateResponse } from '../types/execution';
import type { RouteMatchResponse } from '../types/chat';

export async function matchWorkflowRoute(
  message: string,
  llmConfigId?: string,
  options?: {
    documentContext?: string;
    attachmentSummaries?: string;
    routingContext?: {
      prior_suggested_workflow_id?: string;
      prior_suggested_workflow_name?: string;
      rejection_reason?: string;
      clarification_notes?: string;
    };
    conversationHistory?: { role: string; content: string }[];
    jobPositionId?: string;
  },
): Promise<RouteMatchResponse> {
  const summary = options?.attachmentSummaries ?? options?.documentContext;
  const { data } = await apiClient.post<RouteMatchResponse>('/chat/route/match', {
    message,
    llm_config_id: llmConfigId,
    document_context: options?.documentContext,
    attachment_summaries: summary,
    routing_context: options?.routingContext,
    conversation_history: options?.conversationHistory,
    job_position_id: options?.jobPositionId,
  });
  return data;
}

export async function uploadAttachment(
  file: File,
  options?: { workflowId?: string; deferProcessing?: boolean },
): Promise<UploadResponse> {
  const form = new FormData();
  form.append('file', file);
  const params: Record<string, string> = {};
  if (options?.workflowId != null) params.workflow_id = options.workflowId;
  const defer = options?.deferProcessing ?? true;
  params.defer_processing = String(defer);
  const { data } = await apiClient.post<UploadResponse>('/attachments/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params,
  });
  return data;
}

export async function terminateThread(threadId: string): Promise<TerminateResponse> {
  const { data } = await apiClient.post(`/threads/${threadId}/terminate`);
  return data;
}

export async function refreshSignedUrl(params: {
  storagePath?: string;
  signedUrl?: string;
}): Promise<string> {
  const { data } = await apiClient.post<{ signed_url: string }>(
    '/attachments/refresh-url',
    {
      storage_path: params.storagePath,
      signed_url: params.signedUrl,
    },
  );
  return data.signed_url;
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
