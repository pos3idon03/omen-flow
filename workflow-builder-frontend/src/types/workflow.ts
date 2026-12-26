export interface TriggerInfo {
  trigger_service: string;
}

export type PIIStrategy = 'redact' | 'mask' | 'block';

export type PIITypeKey =
  | 'email'
  | 'credit_card'
  | 'phone'
  | 'ssn'
  | 'ip'
  | 'api_key';

export interface PIIGuardConfig {
  enabled: boolean;
  strategy: PIIStrategy;
  pii_types: PIITypeKey[];
  apply_to_input: boolean;
  hold_back_images?: boolean;
  apply_to_output: boolean;
  whitelisted_emails: string[];
}

export const HOLD_BACK_IMAGES_HELP =
  "Images can't be checked for personal data. When on, they are not sent to a model, which includes models that make images or videos, and scans are read only on this server, which can be less accurate. It then applies to the whole workflow. Your administrator can turn this on for everyone.";

export interface WorkflowScheduleInfo {
  id: string;
  workflow_id: string;
  enabled: boolean;
  interval_preset: string;
  cron_expression: string | null;
  start_at: string;
  end_at: string | null;
  next_run_at: string;
  last_run_at: string | null;
}

export interface WorkflowSummary {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string | null;
  node_count: number;
  edge_count: number;
  triggers: TriggerInfo[];
  pii_guard_config: PIIGuardConfig | null;
  schedule_config: WorkflowScheduleInfo | null;
}

export interface WorkflowStateConfig {
  max_iterations?: number;
}

export interface WorkflowMemoryConfig {
  short_term?: boolean;
  long_term?: boolean;
  db_url?: string;
}

export interface WorkflowDetail {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string | null;
  nodes: NodeResponse[];
  edges: EdgeResponse[];
  /** The company description (SOUL) goes to the steps, unless `use_soul` is false. */
  state?: { use_soul?: boolean } | null;
}

export interface CreateWorkflowRequest {
  name: string;
  description: string;
}

export interface UpdateWorkflowRequest {
  name?: string;
  description?: string;
  state_config?: WorkflowStateConfig;
  memory_config?: WorkflowMemoryConfig;
  use_soul?: boolean;
}

import type { NodeResponse } from './node';
import type { EdgeResponse } from './edge';
