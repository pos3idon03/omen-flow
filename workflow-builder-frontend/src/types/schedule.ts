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
  /** Whose connected OAuth accounts a scheduled run uses: whoever last saved the schedule. */
  runs_as?: string | null;
  /** The workflow or its tools changed since then, so scheduled runs are skipped until it is saved again. */
  needs_resave?: boolean;
}

export interface UpsertScheduleRequest {
  interval_preset: IntervalPreset;
  cron_expression?: string;
  prompt?: string;
  start_at: string;
  end_at?: string | null;
}
