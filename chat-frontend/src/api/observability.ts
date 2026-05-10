import apiClient from './client';

export interface WorkflowAvgDuration {
  workflow_id: string;
  avg_duration_ms: number | null;
  sample_count: number;
}

export async function fetchWorkflowAvgDuration(
  workflowId: string,
  days = 7,
): Promise<WorkflowAvgDuration> {
  const { data } = await apiClient.get<WorkflowAvgDuration>(
    `/observability/workflows/${workflowId}/avg-duration`,
    { params: { days } },
  );
  return data;
}
