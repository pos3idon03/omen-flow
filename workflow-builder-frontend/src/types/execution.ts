export interface CompileResponse {
  workflow_id: string;
  status: string;
  node_count: number;
  edge_count: number;
}

export interface Attachment {
  file_url: string;
  file_type: 'image' | 'voice' | 'excel' | 'powerpoint' | 'pdf' | 'document';
  mime_type: string;
  original_name: string;
  extracted_text?: string;
  ocr_text?: string;
  image_url?: string;
  storage_path?: string;
  document_id?: string;
  total_pages?: number;
  shared_filename?: string;
}

export interface UploadResponse {
  status: string;
  attachment: Attachment;
}

export interface ExecuteRequest {
  message: string;
  thread_id?: string;
  attachments?: Attachment[];
}

export interface NodeOutput {
  node: string;
  output: string;
}

export interface ExecuteResponse {
  thread_id: string;
  workflow_id: string;
  response: string;
  node_outputs: NodeOutput[];
  steps_executed: number;
}

export interface ThreadHistoryResponse {
  thread_id: string;
  messages: unknown[];
  response: string;
}

/** How a stop ended. Only `ended` says that the run was certainly stopped. */
export type StopOutcome = 'ended' | 'not_yet' | 'not_begun' | 'over' | 'nothing' | 'unknown' | 'failed';

export interface TerminateResponse {
  terminated: boolean;
  outcome: StopOutcome;
  thread_id: string;
  message: string;
}

export interface SSEEvent {
  type: 'thread_id' | 'chunk' | 'done' | 'terminated';
  thread_id?: string;
  node?: string;
  content?: string;
  response?: string;
}
