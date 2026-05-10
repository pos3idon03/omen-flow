import apiClient from './client';
import type { JobPosition, JobPositionListResponse } from '../types/workflow';

export async function listJobPositions(): Promise<JobPositionListResponse> {
  const { data } = await apiClient.get('/job-positions');
  return data;
}

export async function getJobPosition(id: string): Promise<JobPosition> {
  const { data } = await apiClient.get(`/job-positions/${id}`);
  return data;
}
