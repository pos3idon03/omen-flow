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
