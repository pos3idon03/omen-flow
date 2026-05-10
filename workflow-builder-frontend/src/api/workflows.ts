import apiClient from './client';
import type {
  WorkflowSummary,
  WorkflowDetail,
  WorkflowManifest,
  CreateWorkflowRequest,
  UpdateWorkflowRequest,
  PIIGuardConfig,
} from '../types/workflow';
import type { WorkflowMemory, UpdateMemoryRequest, CreateMemoryRequest } from '../types/memory';

export async function listWorkflows(
  limit = 50,
  offset = 0
): Promise<WorkflowSummary[]> {
  const { data } = await apiClient.get('/workflows', {
    params: { limit, offset },
  });
  return data;
}

export async function getWorkflow(id: string): Promise<WorkflowDetail> {
  const { data } = await apiClient.get(`/workflows/${id}`);
  return data;
}

export async function createWorkflow(
  req: CreateWorkflowRequest
): Promise<WorkflowSummary> {
  const { data } = await apiClient.post('/workflows', req);
  return data;
}

export async function updateWorkflow(
  id: string,
  req: UpdateWorkflowRequest
): Promise<WorkflowSummary> {
  const { data } = await apiClient.put(`/workflows/${id}`, req);
  return data;
}

export async function deleteWorkflow(id: string): Promise<void> {
  await apiClient.delete(`/workflows/${id}`);
}

export async function updateGuardrails(
  id: string,
  config: Partial<PIIGuardConfig>
): Promise<WorkflowSummary> {
  const { data } = await apiClient.patch(`/workflows/${id}/guardrails`, config);
  return data;
}

export async function getManifest(id: string): Promise<WorkflowManifest> {
  const { data } = await apiClient.get(`/workflows/${id}/manifest`);
  return data;
}

export async function listWorkflowMemories(
  workflowId: string,
  memoryType?: string,
  limit = 50,
  offset = 0,
): Promise<WorkflowMemory[]> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/memories`, {
    params: { memory_type: memoryType, limit, offset },
  });
  return data;
}

export async function createWorkflowMemory(
  workflowId: string,
  body: CreateMemoryRequest,
): Promise<WorkflowMemory> {
  const { data } = await apiClient.post(`/workflows/${workflowId}/memories`, body);
  return data;
}

export async function updateWorkflowMemory(
  workflowId: string,
  memoryId: string,
  body: UpdateMemoryRequest,
): Promise<WorkflowMemory> {
  const { data } = await apiClient.patch(
    `/workflows/${workflowId}/memories/${memoryId}`,
    body,
  );
  return data;
}

export async function deleteWorkflowMemory(
  workflowId: string,
  memoryId: string,
): Promise<void> {
  await apiClient.delete(`/workflows/${workflowId}/memories/${memoryId}`);
}
