export type IntervalPreset =
  | '1m'
  | '15m'
  | '30m'
  | '1h'
  | '12h'
  | '1d'
  | '3d'
  | '1w'
  | '2w'
  | '1M'
  | '1y'
  | 'custom';

export interface WorkflowSchedule {
  id: string;
  workflow_id: string;
  enabled: boolean;
  interval_preset: IntervalPreset;
  cron_expression: string | null;
  prompt: string;
  start_at: string;
  end_at: string | null;
  next_run_at: string;
  last_run_at: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface UpsertScheduleRequest {
  interval_preset: IntervalPreset;
  cron_expression?: string;
  prompt?: string;
  start_at: string;
  end_at?: string | null;
}
