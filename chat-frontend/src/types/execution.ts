import type { ApprovalMetadata } from './approval';
import type { PlanStep } from '../utils/runProgress';
import type { WorkflowMatch } from './chat';

export interface Attachment {
  file_url: string;
  file_type: 'image' | 'voice' | 'excel' | 'powerpoint' | 'pdf' | 'document' | 'text';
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

export type StopOutcome = 'ended' | 'not_yet' | 'not_begun' | 'over' | 'nothing' | 'unknown' | 'failed';

export interface TerminateResponse {
  terminated: boolean;
  outcome: StopOutcome;
  thread_id: string;
  message: string;
}

/** The fields of the question in an event or in a refusal (`describe_pause` in the backend). */
export interface QuestionFields {
  thread_id?: string;
  workflow_id?: string;
  interrupt_id?: string;
  interrupt_prompt?: string;
  interrupt_node?: string;
  interrupt_content?: string;
  interrupt_type?: string;
  notification_channel?: string;
  /** The run that goes on after a reviewer's answer. */
  resume_run_id?: string;
  tool_name?: string;
  tool_display_name?: string;
  agent_name?: string;
  /** Cut by the server. The whole ones are in `approval_metadata`. */
  tool_args?: Record<string, string>;
  approval_metadata?: ApprovalMetadata;
}

export interface SSEEvent extends QuestionFields {
  type:
    | 'thread_id'
    | 'chunk'
    | 'done'
    | 'terminated'
    | 'error'
    | 'interrupt'
    | 'guard_pending'
    | 'thinking'
    | 'tool_call'
    | 'status'
    | 'plan_progress'
    | 'routing_step'
    | 'route_proposal'
    | 'doc_progress'
    | 'doc_done';
  node?: string;
  nodes?: string[];
  name?: string;
  /** Of a status: what the agent does now, in words for the person. */
  label?: string;
  phase?: string;
  /** Of a plan_progress: the whole plan of the agent. */
  steps?: PlanStep[];
  content?: string;
  message?: string;
  /** Of an error: what a screen can do about it, with the question that is open now. */
  code?: string;
  question?: QuestionFields;
  /** Of an error: nothing was taken, so what was sent can be sent again. */
  refused?: boolean;
  response?: string;
  /** Of a done: how the answer came about, in one line. */
  run_summary?: string;
  /** Of a done: the answer speaks of the results that came before it. */
  partial_results?: boolean;
  /** Of a route_proposal. */
  matched_workflow?: WorkflowMatch;
  alternatives?: WorkflowMatch[];
  workflow_name?: string;
  trace_id?: string;
  path_taken?: string[];
  /** Of a done, an error and a terminated: the files that the run made. */
  attachments?: Attachment[];
  step?: string;
  detail?: string;
  step_number?: number;
  total_steps?: number;
  /** Of a doc_progress and a doc_done: the place of the file in the message. None from an older server. */
  index?: number;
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
  index?: number;
  filename: string;
  step: string;
  progress: number;
  page?: number;
  totalPages?: number;
  method?: string;
  done: boolean;
}
