import apiClient from './client';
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
