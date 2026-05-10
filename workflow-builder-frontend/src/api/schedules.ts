import apiClient from './client';
import type { WorkflowSchedule, UpsertScheduleRequest } from '../types/schedule';

export async function getSchedule(workflowId: string): Promise<WorkflowSchedule> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/schedule`);
  return data;
}

export async function upsertSchedule(
  workflowId: string,
  req: UpsertScheduleRequest,
): Promise<WorkflowSchedule> {
  const { data } = await apiClient.put(`/workflows/${workflowId}/schedule`, req);
  return data;
}

export async function deleteSchedule(workflowId: string): Promise<void> {
  await apiClient.delete(`/workflows/${workflowId}/schedule`);
}
