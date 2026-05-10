import apiClient from './client';
import type {
  EdgeListResponse,
  CreateEdgeRequest,
  CreateEdgeResponse,
} from '../types/edge';

export async function listEdges(
  workflowId: string
): Promise<EdgeListResponse> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/edges`);
  return data;
}

export async function createEdge(
  workflowId: string,
  req: CreateEdgeRequest
): Promise<CreateEdgeResponse> {
  const { data } = await apiClient.post(
    `/workflows/${workflowId}/edges`,
    req
  );
  return data;
}

export async function deleteEdge(
  workflowId: string,
  edgeId: string
): Promise<void> {
  await apiClient.delete(`/workflows/${workflowId}/edges/${edgeId}`);
}
