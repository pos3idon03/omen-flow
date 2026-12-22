import type { StopOutcome } from './execution';

export interface TokenUsagePoint {
  date: string;
  prompt_tokens: number;
  /** The part of `prompt_tokens` that came from the provider's cache. Never add it to a total. 0: none, or not recorded. */
  cached_prompt_tokens?: number;
  completion_tokens: number;
  total_tokens: number;
  prompt_tokens_cost: number;
  completion_tokens_cost: number;
  total_cost: number;
}

export interface ModelUsage {
  model: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  run_count: number;
  prompt_tokens_cost: number;
  completion_tokens_cost: number;
  total_cost: number;
}

export interface WorkflowUsage {
  workflow_id: string;
  workflow_name: string;
  total_tokens: number;
  run_count: number;
  prompt_tokens_cost: number;
  completion_tokens_cost: number;
  total_cost: number;
}

export interface AgentUsage {
  agent_name: string;
  node_type: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  run_count: number;
  prompt_tokens_cost: number;
  completion_tokens_cost: number;
  total_cost: number;
}

export interface OtherUsage {
  source_label: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  prompt_tokens_cost: number;
  completion_tokens_cost: number;
  total_cost: number;
}

export interface UsageSummary {
  total_tokens: number;
  prompt_tokens?: number;
  /** The part of `prompt_tokens` that came from the provider's cache. Never add it to a total. 0: none, or not recorded. */
  cached_prompt_tokens?: number;
  prompt_tokens_cost: number;
  completion_tokens_cost: number;
  total_cost: number;
  total_runs: number;
  avg_tokens_per_run: number;
  top_model: string;
  period_days: number;
}

export interface TokenUsageOverTimeResponse {
  data: TokenUsagePoint[];
  granularity: string;
}

export interface UsageByModelResponse {
  data: ModelUsage[];
}

export interface UsageByWorkflowResponse {
  data: WorkflowUsage[];
}

export interface UsageByAgentResponse {
  data: AgentUsage[];
}

export interface UsageOtherResponse {
  data: OtherUsage[];
}

export interface WorkflowListItem {
  workflow_id: string;
  workflow_name: string;
  total_runs: number;
  total_tokens: number;
  prompt_tokens: number;
  /** Part of `prompt_tokens`; see `TokenUsagePoint`. */
  cached_prompt_tokens?: number;
  completion_tokens: number;
  total_cost: number;
}

export interface WorkflowListResponse {
  data: WorkflowListItem[];
  total: number;
}

export interface DailyRunCount {
  date: string;
  count: number;
}

export interface EvaluationDimension {
  name: string;
  score: number;
  explanation: string;
}

export interface TraceEvaluationSummary {
  overall_score: number | null;
  dimensions: EvaluationDimension[];
  status: string;
  path_taken: string[];
}

export interface EvaluationAverages {
  avg_overall: number;
  avg_factual_accuracy: number;
  avg_logic_reasoning: number;
  avg_safety_compliance: number;
  evaluated_runs: number;
}

export interface DailyEvaluationScore {
  date: string;
  avg_factual_accuracy: number;
  avg_logic_reasoning: number;
  avg_safety_compliance: number;
  avg_overall: number;
}

export interface WorkflowDetail {
  workflow_id: string;
  workflow_name: string;
  total_runs: number;
  prompt_tokens: number;
  /** Part of `prompt_tokens`; see `TokenUsagePoint`. */
  cached_prompt_tokens?: number;
  completion_tokens: number;
  total_cost: number;
  cost_per_run: number;
  tokens_per_run_input: number;
  tokens_per_run_output: number;
  daily_runs: DailyRunCount[];
  evaluation_averages?: EvaluationAverages | null;
  daily_evaluation_scores?: DailyEvaluationScore[];
}

export interface TraceSummary {
  thread_id: string;
  workflow_name: string;
  prompt_tokens: number;
  completion_tokens: number;
  started_at: string | null;
  duration_ms: number | null;
  total_cost: number;
  evaluation?: TraceEvaluationSummary | null;
}

export interface TraceListResponse {
  data: TraceSummary[];
  total: number;
}

export type LiveRunStatus = 'running' | 'to_be_approved' | 'interrupted' | 'error';

export interface LiveRunItem {
  thread_id: string;
  workflow_id: string;
  workflow_name: string;
  started_at: string | null;
  current_step: string;
  status: LiveRunStatus;
  /** Why a run with an error did not finish, when that is known. */
  reason?: string;
}

export interface LiveRunsResponse {
  data: LiveRunItem[];
}

export interface ForceStopResponse {
  stopped: boolean;
  outcome: StopOutcome;
  thread_id: string;
  in_memory_cancelled: boolean;
  /** Empty when `stopped` is true. */
  message: string;
}

export interface AgentListItem {
  agent_name: string;
  node_type: string;
  total_runs: number;
  prompt_tokens: number;
  /** Part of `prompt_tokens`; see `TokenUsagePoint`. */
  cached_prompt_tokens?: number;
  completion_tokens: number;
  total_tokens: number;
  total_cost: number;
}

export interface AgentListResponse {
  data: AgentListItem[];
  total: number;
}

export interface AgentDetail {
  agent_name: string;
  node_type: string;
  total_runs: number;
  prompt_tokens: number;
  /** Part of `prompt_tokens`; see `TokenUsagePoint`. */
  cached_prompt_tokens?: number;
  completion_tokens: number;
  total_cost: number;
  cost_per_run: number;
  tokens_per_run_input: number;
  tokens_per_run_output: number;
  daily_runs: DailyRunCount[];
}

export interface AgentTraceSummary {
  thread_id: string;
  workflow_name: string;
  prompt_tokens: number;
  completion_tokens: number;
  context_used_tokens: number;
  context_window_size: number | null;
  context_used_percent: number | null;
  started_at: string | null;
  duration_ms: number | null;
  total_cost: number;
}

export interface AgentTraceListResponse {
  data: AgentTraceSummary[];
  total: number;
}
