import apiClient from './client';
import type { WorkflowSummary } from '../types/workflow';

export async function listWorkflows(
  jobPositionId?: string,
): Promise<WorkflowSummary[]> {
  const params = jobPositionId ? { job_position_id: jobPositionId } : {};
  const { data } = await apiClient.get('/chat/workflows', { params });
  return data;
}
