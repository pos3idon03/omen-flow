import apiClient, { getAuthHeaders } from './client';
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
  const controller = new AbortController();
  const baseURL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

  fetch(`${baseURL}/workflows/${workflowId}/nodes/${nodeId}/test/stream`, {
    method: 'POST',
    headers: getAuthHeaders(),
    body: JSON.stringify({ message, attachments }),
    signal: controller.signal,
  })
    .then(async (response) => {
      if (!response.ok) {
        throw new Error(`Test stream failed: ${response.status}`);
      }
      const reader = response.body?.getReader();
      if (!reader) throw new Error('No readable stream');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            try {
              const parsed = JSON.parse(line.slice(6)) as NodeTestEvent;
              onEvent(parsed);
            } catch {
              /* skip non-JSON lines */
            }
          }
        }
      }
      onDone();
    })
    .catch((err) => {
      if (err.name !== 'AbortError') onError(err);
    });

  return controller;
}
