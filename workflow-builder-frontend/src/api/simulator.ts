import apiClient, { getAuthHeaders } from './client';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export interface SimulatorSuite {
  id: string;
  entity_type: 'workflow' | 'agent';
  entity_id: string;
  name: string;
  description: string;
  scenarios: SimulatorScenario[];
  evaluators: EvaluatorRule[];
  settings: SuiteSettings;
  created_at: string;
  updated_at: string;
}

export interface SimulatorScenario {
  input_message: string;
  expected_output: string;
  input_attachments?: any[];
  tags: string[];
}

export interface EvaluatorRule {
  type: string;
  tool_name?: string;
  field?: string;
  value?: any;
  min_count?: number;
  contains?: string;
  not_contains?: string;
  not_empty?: boolean;
  pattern?: string;
  target?: string;
  must_match?: boolean;
  sequence?: string[];
  strict?: boolean;
  expected?: string;
  required?: boolean;
  min_calls?: number;
  check?: string;
  min_length?: number;
  max_length?: number;
}

export interface SuiteSettings {
  run_static_analysis: boolean;
  timeout_per_scenario_s: number;
  max_concurrent: number;
}

export interface SimulatorRun {
  id: string;
  suite_id: string;
  entity_type: string;
  entity_id: string;
  status: string;
  total_scenarios: number;
  passed: number;
  failed: number;
  overall_score: number | null;
  health_score: number | null;
  results: ScenarioRunResult[];
  trace_data: any[];
  eval_results: any;
  static_analysis: StaticAnalysisResult | null;
  summary: RunSummary;
  run_label: string | null;
  is_baseline: boolean;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ScenarioRunResult {
  scenario_index: number;
  input_message: string;
  expected_output: string;
  actual_output: string;
  passed: boolean;
  eval_score: number;
  latency_s: number;
  traces: ToolTrace[];
  eval_results: TraceEvalResult | null;
  tool_sequence: string[];
}

export interface ToolTrace {
  tool_name: string;
  tool_args: any;
  tool_response: string;
  source_tool: string;
  latency_ms: number;
  timestamp: string;
  sequence_index: number;
}

export interface TraceEvalResult {
  results: EvalResultItem[];
  overall_passed: boolean;
  overall_score: number;
  summary: string;
}

export interface EvalResultItem {
  evaluator_type: string;
  name: string;
  passed: boolean;
  score: number;
  explanation: string;
  details: any;
}

export interface StaticAnalysisResult {
  passed: boolean;
  error_count: number;
  warning_count: number;
  info_count: number;
  issues: StaticIssue[];
}

export interface StaticIssue {
  severity: 'error' | 'warning' | 'info';
  category: string;
  message: string;
  node_name: string;
  details: any;
}

export interface RunSummary {
  avg_latency_s: number;
  avg_eval_score: number;
  total_tool_calls: number;
  scenarios_run: number;
}

export interface HealthScore {
  entity_type: string;
  entity_id: string;
  health_score: number | null;
  last_run: {
    id: string;
    overall_score: number | null;
    passed: number;
    failed: number;
    total_scenarios: number;
    completed_at: string | null;
  } | null;
  phoenix: {
    phoenix_project: string;
    avg_score: number;
    pass_rate: number;
    total_annotations: number;
  } | null;
}

export interface RunProgressEvent {
  type: 'run_started' | 'progress' | 'scenario_result' | 'static_analysis' | 'done' | 'error';
  run_id?: string;
  total?: number;
  completed?: number;
  current_scenario?: string;
  index?: number;
  passed?: boolean;
  score?: number;
  latency_s?: number;
  tool_count?: number;
  overall_score?: number;
  health_score?: number;
  failed?: number;
  summary?: RunSummary;
  message?: string;
  error_count?: number;
  warning_count?: number;
}

// ---------------------------------------------------------------------------
// Suites
// ---------------------------------------------------------------------------

export async function createSuite(payload: {
  entity_type: string;
  entity_id: string;
  name: string;
  description?: string;
  scenarios?: SimulatorScenario[];
  evaluators?: EvaluatorRule[];
  settings?: Partial<SuiteSettings>;
}): Promise<SimulatorSuite> {
  const { data } = await apiClient.post('/simulator/suites', payload);
  return data;
}

export async function listSuites(params?: {
  entity_type?: string;
  entity_id?: string;
}): Promise<SimulatorSuite[]> {
  const { data } = await apiClient.get('/simulator/suites', { params });
  return data;
}

export async function getSuite(suiteId: string): Promise<SimulatorSuite> {
  const { data } = await apiClient.get(`/simulator/suites/${suiteId}`);
  return data;
}

export async function updateSuite(
  suiteId: string,
  payload: Partial<{
    name: string;
    description: string;
    scenarios: SimulatorScenario[];
    evaluators: EvaluatorRule[];
    settings: SuiteSettings;
  }>,
): Promise<SimulatorSuite> {
  const { data } = await apiClient.put(`/simulator/suites/${suiteId}`, payload);
  return data;
}

export async function deleteSuite(suiteId: string): Promise<void> {
  await apiClient.delete(`/simulator/suites/${suiteId}`);
}

// ---------------------------------------------------------------------------
// Runs
// ---------------------------------------------------------------------------

export async function startSuiteRun(
  suiteId: string,
  onEvent: (event: RunProgressEvent) => void,
  options?: { run_label?: string },
): Promise<void> {
  const body = { run_label: options?.run_label ?? null };

  const response = await fetch(`${BASE_URL}/simulator/suites/${suiteId}/run`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    throw new Error(`Simulator run failed: ${response.statusText}`);
  }

  const reader = response.body?.getReader();
  if (!reader) throw new Error('No response body');

  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    for (const line of lines) {
      const trimmed = line.trim();
      if (trimmed.startsWith('data: ')) {
        try {
          const parsed: RunProgressEvent = JSON.parse(trimmed.slice(6));
          onEvent(parsed);
        } catch {
          // skip unparseable
        }
      }
    }
  }
}

export async function listRuns(params?: {
  entity_id?: string;
  suite_id?: string;
}): Promise<SimulatorRun[]> {
  const { data } = await apiClient.get('/simulator/runs', { params });
  return data;
}

export async function getRun(runId: string): Promise<SimulatorRun> {
  const { data } = await apiClient.get(`/simulator/runs/${runId}`);
  return data;
}

export async function setBaseline(runId: string): Promise<void> {
  await apiClient.post(`/simulator/runs/${runId}/baseline`);
}

export async function exportToPhoenix(runId: string): Promise<{ status: string; phoenix_project?: string }> {
  const { data } = await apiClient.post(`/simulator/runs/${runId}/export-phoenix`);
  return data;
}

// ---------------------------------------------------------------------------
// Static Analysis
// ---------------------------------------------------------------------------

export async function runStaticAnalysis(
  entityType: string,
  entityId: string,
): Promise<StaticAnalysisResult> {
  const { data } = await apiClient.post(`/simulator/analyze/${entityType}/${entityId}`);
  return data;
}

// ---------------------------------------------------------------------------
// Health Score
// ---------------------------------------------------------------------------

export async function getHealthScore(
  entityType: string,
  entityId: string,
): Promise<HealthScore> {
  const { data } = await apiClient.get(`/simulator/health/${entityType}/${entityId}`);
  return data;
}
