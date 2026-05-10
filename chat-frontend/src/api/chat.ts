import apiClient, { getAuthHeaders } from './client';
import type { Attachment, UploadResponse, TerminateResponse, SSEEvent } from '../types/execution';
import type { RouteMatchResponse } from '../types/chat';

export function streamChatRoute(
  message: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  options?: {
    llmConfigId?: string;
    threadId?: string;
    attachments?: Attachment[];
    attachmentSummaries?: string;
  },
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  fetch(`${baseURL}/chat/route/stream`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({
      message,
      llm_config_id: options?.llmConfigId,
      thread_id: options?.threadId,
      attachments: options?.attachments,
      attachment_summaries: options?.attachmentSummaries,
    }),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw new Error(`Stream failed: ${response.status}`);
      const reader = response.body?.getReader();
      if (!reader) throw new Error('No readable stream');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              onEvent(JSON.parse(line.slice(6)));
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

export function streamWorkflowExecution(
  workflowId: string,
  message: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  options?: {
    threadId?: string;
    attachments?: Attachment[];
  },
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  fetch(`${baseURL}/workflows/${workflowId}/execute/stream`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({
      message,
      thread_id: options?.threadId,
      attachments: options?.attachments,
    }),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw new Error(`Stream failed: ${response.status}`);
      const reader = response.body?.getReader();
      if (!reader) throw new Error('No readable stream');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              onEvent(JSON.parse(line.slice(6)));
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

export function streamResumeWorkflow(
  threadId: string,
  workflowId: string,
  input: string,
  onEvent: (event: SSEEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
  options?: { useChat?: boolean },
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  const endpoint = options?.useChat
    ? `${baseURL}/chat/threads/${threadId}/resume/stream`
    : `${baseURL}/threads/${threadId}/resume/stream`;

  fetch(endpoint, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ workflow_id: workflowId, input }),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) throw new Error(`Resume stream failed: ${response.status}`);
      const reader = response.body?.getReader();
      if (!reader) throw new Error('No readable stream');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              onEvent(JSON.parse(line.slice(6)));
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
