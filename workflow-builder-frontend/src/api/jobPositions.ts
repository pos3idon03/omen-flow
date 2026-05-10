import apiClient from './client';
import type {
  JobPosition,
  JobPositionListResponse,
  CreateJobPositionRequest,
  UpdateJobPositionRequest,
  AllocateWorkflowsRequest,
  AllocateAgentsRequest,
  OfficeJobPositionsListResponse,
} from '../types/jobPosition';

export async function listJobPositions(
  departmentId?: string,
): Promise<JobPositionListResponse> {
  const params = departmentId ? { department_id: departmentId } : {};
  const { data } = await apiClient.get('/job-positions', { params });
  return data;
}

export async function getJobPosition(id: string): Promise<JobPosition> {
  const { data } = await apiClient.get(`/job-positions/${id}`);
  return data;
}

export async function createJobPosition(
  req: CreateJobPositionRequest,
): Promise<JobPosition> {
  const { data } = await apiClient.post('/job-positions', req);
  return data;
}

export async function updateJobPosition(
  id: string,
  req: UpdateJobPositionRequest,
): Promise<JobPosition> {
  const { data } = await apiClient.put(`/job-positions/${id}`, req);
  return data;
}

export async function deleteJobPosition(id: string): Promise<void> {
  await apiClient.delete(`/job-positions/${id}`);
}

export async function setPositionWorkflows(
  id: string,
  req: AllocateWorkflowsRequest,
): Promise<void> {
  await apiClient.put(`/job-positions/${id}/workflows`, req);
}

export async function setPositionAgents(
  id: string,
  req: AllocateAgentsRequest,
): Promise<void> {
  await apiClient.put(`/job-positions/${id}/agents`, req);
}

export async function listOfficeJobPositions(): Promise<OfficeJobPositionsListResponse> {
  const { data } = await apiClient.get('/office/job-positions');
  return data;
}
