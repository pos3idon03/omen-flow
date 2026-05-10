import type { Attachment } from './execution';

export interface GoldenScenario {
  id: string;
  workflow_id: string;
  input_message: string;
  expected_output: string;
  tags: string[];
  status: string;
  input_attachments: Attachment[];
  expected_output_attachments: Attachment[];
  created_at: string | null;
}

export interface AccuracyDimension {
  name: string;
  score: number;
  explanation: string;
}

export interface ScenarioResult {
  scenario_id: string;
  input_message: string;
  expected_output: string;
  actual_output: string;
  passed: boolean;
  score: number;
  dimensions: AccuracyDimension[];
  explanation: string;
  latency_s: number;
}

export interface AccuracyRunSummary {
  avg_correctness: number;
  avg_completeness: number;
  avg_quality: number;
  avg_latency_s: number;
}

export interface AccuracyRun {
  id: string;
  workflow_id: string;
  status: string;
  total_scenarios: number;
  passed: number;
  failed: number;
  overall_score: number | null;
  results: ScenarioResult[];
  summary: AccuracyRunSummary;
  run_label: string | null;
  is_baseline: boolean;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
}

export interface AccuracyRunListItem {
  id: string;
  workflow_id: string;
  status: string;
  total_scenarios: number;
  passed: number;
  failed: number;
  overall_score: number | null;
  summary: AccuracyRunSummary;
  run_label: string | null;
  is_baseline: boolean;
  created_at: string | null;
}

export interface RunProgressEvent {
  type: 'run_started' | 'progress' | 'scenario_result' | 'done' | 'error';
  run_id?: string;
  completed?: number;
  total?: number;
  current_scenario?: string;
  index?: number;
  passed?: boolean;
  score?: number;
  scenario_id?: string;
  overall_score?: number;
  failed?: number;
  summary?: AccuracyRunSummary;
  message?: string;
}
