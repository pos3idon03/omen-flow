import apiClient from './client';
import type {
  UsageSummary,
  TokenUsageOverTimeResponse,
  UsageByModelResponse,
  UsageByWorkflowResponse,
  UsageByAgentResponse,
  UsageOtherResponse,
  WorkflowListResponse,
  WorkflowDetail,
  TraceListResponse,
  LiveRunsResponse,
  ForceStopResponse,
  AgentListResponse,
  AgentDetail,
  AgentTraceListResponse,
} from '../types/observability';

function dateParams(startDate?: string, endDate?: string) {
  const params: Record<string, string> = {};
  if (startDate) params.start_date = startDate;
  if (endDate) params.end_date = endDate;
  return params;
}

export async function fetchUsageSummary(
  startDate?: string,
  endDate?: string,
): Promise<UsageSummary> {
  const { data } = await apiClient.get('/observability/summary', {
    params: dateParams(startDate, endDate),
  });
  return data;
}

export async function fetchTokenUsageOverTime(
  startDate?: string,
  endDate?: string,
  granularity = 'day',
): Promise<TokenUsageOverTimeResponse> {
  const { data } = await apiClient.get('/observability/token-usage', {
    params: { ...dateParams(startDate, endDate), granularity },
  });
  return data;
}

export async function fetchUsageByModel(
  startDate?: string,
  endDate?: string,
): Promise<UsageByModelResponse> {
  const { data } = await apiClient.get('/observability/usage-by-model', {
    params: dateParams(startDate, endDate),
  });
  return data;
}

export async function fetchUsageByWorkflow(
  startDate?: string,
  endDate?: string,
): Promise<UsageByWorkflowResponse> {
  const { data } = await apiClient.get('/observability/usage-by-workflow', {
    params: dateParams(startDate, endDate),
  });
  return data;
}

export async function fetchUsageByAgent(
  startDate?: string,
  endDate?: string,
): Promise<UsageByAgentResponse> {
  const { data } = await apiClient.get('/observability/usage-by-agent', {
    params: dateParams(startDate, endDate),
  });
  return data;
}

export async function fetchUsageOther(
  startDate?: string,
  endDate?: string,
): Promise<UsageOtherResponse> {
  const { data } = await apiClient.get('/observability/usage-other', {
    params: dateParams(startDate, endDate),
  });
  return data;
}

export async function fetchWorkflows(
  startDate?: string,
  endDate?: string,
  limit = 50,
  offset = 0,
): Promise<WorkflowListResponse> {
  const { data } = await apiClient.get('/observability/workflows', {
    params: { ...dateParams(startDate, endDate), limit, offset },
  });
  return data;
}

export async function fetchWorkflowDetail(
  workflowId: string,
  startDate?: string,
  endDate?: string,
): Promise<WorkflowDetail> {
  const { data } = await apiClient.get(
    `/observability/workflows/${encodeURIComponent(workflowId)}`,
    { params: dateParams(startDate, endDate) },
  );
  return data;
}

export async function fetchWorkflowTraces(
  workflowId: string,
  startDate?: string,
  endDate?: string,
  limit = 10,
  offset = 0,
): Promise<TraceListResponse> {
  const { data } = await apiClient.get(
    `/observability/workflows/${encodeURIComponent(workflowId)}/traces`,
    { params: { ...dateParams(startDate, endDate), limit, offset } },
  );
  return data;
}

export async function fetchLiveRuns(): Promise<LiveRunsResponse> {
  const { data } = await apiClient.get('/observability/live-runs');
  return data;
}

export async function forceStopRun(threadId: string): Promise<ForceStopResponse> {
  const { data } = await apiClient.post(
    `/observability/live-runs/${encodeURIComponent(threadId)}/force-stop`,
  );
  return data;
}

export async function fetchAgents(
  startDate?: string,
  endDate?: string,
  limit = 50,
  offset = 0,
): Promise<AgentListResponse> {
  const { data } = await apiClient.get('/observability/agents', {
    params: { ...dateParams(startDate, endDate), limit, offset },
  });
  return data;
}

export async function fetchAgentDetail(
  agentName: string,
  startDate?: string,
  endDate?: string,
): Promise<AgentDetail> {
  const { data } = await apiClient.get(
    `/observability/agents/${encodeURIComponent(agentName)}`,
    { params: dateParams(startDate, endDate) },
  );
  return data;
}

export async function fetchAgentTraces(
  agentName: string,
  startDate?: string,
  endDate?: string,
  limit = 10,
  offset = 0,
): Promise<AgentTraceListResponse> {
  const { data } = await apiClient.get(
    `/observability/agents/${encodeURIComponent(agentName)}/traces`,
    { params: { ...dateParams(startDate, endDate), limit, offset } },
  );
  return data;
}
