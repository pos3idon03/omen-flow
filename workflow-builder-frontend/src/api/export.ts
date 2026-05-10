import apiClient from './client';

export type ExportFormat = 'docx' | 'html' | 'pdf' | 'pptx';

interface ExportMessagePayload {
  markdown: string;
  format: ExportFormat;
  filename?: string;
}

interface ConversationMessage {
  role: string;
  content: string;
}

interface ExportConversationPayload {
  messages: ConversationMessage[];
  format: ExportFormat;
  filename?: string;
}

interface ExportResponse {
  signed_url: string;
  filename: string;
}

export async function exportMessage(payload: ExportMessagePayload): Promise<ExportResponse> {
  const { data } = await apiClient.post<ExportResponse>('/export/message', payload);
  return data;
}

export async function exportConversation(payload: ExportConversationPayload): Promise<ExportResponse> {
  const { data } = await apiClient.post<ExportResponse>('/export/conversation', payload);
  return data;
}
