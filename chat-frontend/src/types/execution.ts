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

export interface ExecuteResponse {
  thread_id: string;
  workflow_id: string;
  response: string;
  node_outputs: { node: string; output: string }[];
  steps_executed: number;
}

export interface TerminateResponse {
  terminated: boolean;
  thread_id: string;
  message: string;
}

export interface SSEEvent {
  type:
    | 'thread_id'
    | 'chunk'
    | 'done'
    | 'terminated'
    | 'error'
    | 'routed'
    | 'interrupt'
    | 'thinking'
    | 'tool_call'
    | 'routing_step'
    | 'doc_progress'
    | 'doc_done';
  thread_id?: string;
  node?: string;
  nodes?: string[];
  name?: string;
  content?: string;
  message?: string;
  response?: string;
  workflow_id?: string;
  workflow_name?: string;
  interrupt_prompt?: string;
  interrupt_node?: string;
  interrupt_content?: string;
  interrupt_type?: string;
  notification_channel?: string;
  trace_id?: string;
  path_taken?: string[];
  attachments?: Attachment[];
  step?: string;
  detail?: string;
  step_number?: number;
  total_steps?: number;
  filename?: string;
  progress?: number;
  page?: number;
  total_pages?: number;
  method?: string;
  extracted_text?: string;
}

export interface RoutingStep {
  step: string;
  detail: string;
  stepNumber: number;
  totalSteps: number;
  status: 'active' | 'completed';
}

export interface DocumentProgress {
  filename: string;
  step: string;
  progress: number;
  page?: number;
  totalPages?: number;
  method?: string;
  done: boolean;
}
