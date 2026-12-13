import apiClient from './client';
import { streamPost } from './sse';
import type {
  NodeResponse,
  NodeListResponse,
  CreateNodeRequest,
  CreateNodeResponse,
  UpdateNodeRequest,
} from '../types/node';
import type { Attachment } from '../types/execution';

export async function listNodes(
  workflowId: string
): Promise<NodeListResponse> {
  const { data } = await apiClient.get(`/workflows/${workflowId}/nodes`);
  return data;
}

export async function createNode(
  workflowId: string,
  req: CreateNodeRequest
): Promise<CreateNodeResponse> {
  const { data } = await apiClient.post(
    `/workflows/${workflowId}/nodes`,
    req
  );
  return data;
}

export async function updateNode(
  workflowId: string,
  nodeId: string,
  req: UpdateNodeRequest
): Promise<NodeResponse> {
  const { data } = await apiClient.put(
    `/workflows/${workflowId}/nodes/${nodeId}`,
    req
  );
  return data;
}

export async function updateNodePosition(
  workflowId: string,
  nodeId: string,
  position: { x: number; y: number }
): Promise<NodeResponse> {
  const { data } = await apiClient.patch(
    `/workflows/${workflowId}/nodes/${nodeId}/position`,
    position
  );
  return data;
}

export async function deleteNode(
  workflowId: string,
  nodeId: string
): Promise<void> {
  await apiClient.delete(`/workflows/${workflowId}/nodes/${nodeId}`);
}

export interface NodeTestEvent {
  type: 'chunk' | 'tool_call' | 'tool_result' | 'thinking' | 'done' | 'error';
  content?: string;
  name?: string;
  response?: string;
  message?: string;
}

export function streamNodeTest(
  workflowId: string,
  nodeId: string,
  message: string,
  attachments: Attachment[],
  onEvent: (event: NodeTestEvent) => void,
  onError: (err: Error) => void,
  onDone: () => void,
): AbortController {
  const path = `/workflows/${workflowId}/nodes/${nodeId}/test/stream`;
  return streamPost(path, { message, attachments }, onEvent, onError, onDone, 'Test stream failed');
}
