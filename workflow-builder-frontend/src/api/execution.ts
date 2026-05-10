import apiClient, { getAuthHeaders } from './client';
import type {
  CompileResponse,
  ExecuteRequest,
  ExecuteResponse,
  TerminateResponse,
  UploadResponse,
} from '../types/execution';

export async function compileWorkflow(
  workflowId: string
): Promise<CompileResponse> {
  const { data } = await apiClient.post(`/workflows/${workflowId}/compile`);
  return data;
}

export async function executeWorkflow(
  workflowId: string,
  req: ExecuteRequest
): Promise<ExecuteResponse> {
  const { data } = await apiClient.post(
    `/workflows/${workflowId}/execute`,
    req
  );
  return data;
}

export function streamExecution(
  workflowId: string,
  req: ExecuteRequest,
  onEvent: (event: { type: string; [key: string]: unknown }) => void,
  onError: (err: Error) => void,
  onDone: () => void
): AbortController {
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  fetch(`${baseURL}/workflows/${workflowId}/execute/stream`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(req),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`Stream failed: ${response.status}`);
      }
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
              const parsed = JSON.parse(line.slice(6));
              onEvent(parsed);
            } catch {
              /* skip non-JSON lines */
            }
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

export type PdfOcrMode = 'paddleocr' | 'pymupdf' | 'markitdown' | 'llm_ocr';

export async function uploadAttachment(
  file: File,
  options?: {
    pdfOcrMode?: PdfOcrMode;
    workflowId?: string;
    agentId?: string;
    deferProcessing?: boolean;
  }
): Promise<UploadResponse> {
  const form = new FormData();
  form.append('file', file);
  const params: Record<string, string> = {};
  if (options?.pdfOcrMode != null) params.pdf_ocr_mode = options.pdfOcrMode;
  if (options?.workflowId != null) params.workflow_id = options.workflowId;
  if (options?.agentId != null) params.agent_id = options.agentId;
  const defer = options?.deferProcessing ?? true;
  params.defer_processing = String(defer);
  const { data } = await apiClient.post<UploadResponse>('/attachments/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params,
  });
  return data;
}

export async function terminateThread(
  threadId: string
): Promise<TerminateResponse> {
  const { data } = await apiClient.post(`/threads/${threadId}/terminate`);
  return data;
}
