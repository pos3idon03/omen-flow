import apiClient from './client';
import type {
  CompileResponse,
  TerminateResponse,
  UploadResponse,
} from '../types/execution';

export async function compileWorkflow(
  workflowId: string
): Promise<CompileResponse> {
  const { data } = await apiClient.post(`/workflows/${workflowId}/compile`);
  return data;
}

export async function uploadAttachment(file: File): Promise<UploadResponse> {
  const form = new FormData();
  form.append('file', file);
  const { data } = await apiClient.post<UploadResponse>('/attachments/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function terminateThread(
  threadId: string
): Promise<TerminateResponse> {
  const { data } = await apiClient.post(`/threads/${threadId}/terminate`);
  return data;
}
