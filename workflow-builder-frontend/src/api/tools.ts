import apiClient from './client';
import type {
  ToolResponse,
  ToolListResponse,
  CreateToolRequest,
  UpdateToolRequest,
  TestToolResponse,
  NangoAuthStartResponse,
  NangoAuthVerifyResponse,
  NangoSaveConnectionResponse,
  NangoAuthStatusItem,
  ListMcpToolsResponse,
  ToolSchemaResponse,
  InvokeMcpToolResponse,
  PrettifyResponse,
  McpToolInfo,
  PlaygroundResponse,
} from '../types/tool';

export async function listTools(): Promise<ToolListResponse> {
  const { data } = await apiClient.get('/tools');
  return data;
}

export async function createTool(
  req: CreateToolRequest
): Promise<ToolResponse> {
  const { data } = await apiClient.post('/tools', req);
  return data;
}

export async function updateTool(
  id: string,
  req: UpdateToolRequest
): Promise<ToolResponse> {
  const { data } = await apiClient.put(`/tools/${id}`, req);
  return data;
}

export async function deleteTool(id: string): Promise<void> {
  await apiClient.delete(`/tools/${id}`);
}

export async function testToolConnection(
  id: string,
  apiKey?: string
): Promise<TestToolResponse> {
  const body = apiKey ? { api_key: apiKey } : {};
  const { data } = await apiClient.post(`/tools/${id}/test`, body);
  return data;
}

export async function nangoAuthStart(
  sourceTool: string,
): Promise<NangoAuthStartResponse> {
  const { data } = await apiClient.post('/tools/nango/auth/start', {
    source_tool: sourceTool,
  });
  return data;
}

export async function nangoAuthVerify(
  sourceTool: string,
): Promise<NangoAuthVerifyResponse> {
  const { data } = await apiClient.post('/tools/nango/auth/verify', {
    source_tool: sourceTool,
  });
  return data;
}

export async function nangoSaveConnection(
  sourceTool: string,
  connectionId: string,
): Promise<NangoSaveConnectionResponse> {
  const { data } = await apiClient.post('/tools/nango/auth/save-connection', {
    source_tool: sourceTool,
    connection_id: connectionId,
  });
  return data;
}

export async function nangoAuthStatus(): Promise<NangoAuthStatusItem[]> {
  const { data } = await apiClient.get('/tools/nango/auth/status');
  return data;
}

export async function nangoAuthDisconnect(
  sourceTool: string,
): Promise<void> {
  await apiClient.delete(`/tools/nango/auth/${encodeURIComponent(sourceTool)}`);
}

export async function listMcpTools(
  toolId: string,
): Promise<ListMcpToolsResponse> {
  const { data } = await apiClient.get(`/tools/${toolId}/instructions/mcp-tools`);
  return data;
}

export async function getMcpToolSchema(
  toolId: string,
  toolName: string,
): Promise<ToolSchemaResponse> {
  const { data } = await apiClient.get(
    `/tools/${toolId}/instructions/mcp-tools/${encodeURIComponent(toolName)}/schema`,
  );
  return data;
}

export async function invokeMcpTool(
  toolId: string,
  toolName: string,
  inputData: Record<string, unknown>,
): Promise<InvokeMcpToolResponse> {
  const { data } = await apiClient.post(
    `/tools/${toolId}/instructions/mcp-tools/invoke`,
    { tool_name: toolName, input_data: inputData },
  );
  return data;
}

export async function prettifyInstructions(
  toolId: string,
  rawText: string,
  toolsInfo: McpToolInfo[],
): Promise<PrettifyResponse> {
  const { data } = await apiClient.post(
    `/tools/${toolId}/instructions/prettify`,
    { raw_text: rawText, tools_info: toolsInfo },
  );
  return data;
}

export async function runToolPlayground(
  toolId: string,
  prompt: string,
  attachments?: import('../types/execution').Attachment[],
): Promise<PlaygroundResponse> {
  const body: Record<string, unknown> = { prompt };
  if (attachments && attachments.length > 0) {
    body.attachments = attachments;
  }
  const { data } = await apiClient.post(`/tools/${toolId}/playground`, body);
  return data;
}

/* ── Tool-level memories ── */

import type { WorkflowMemory, UpdateMemoryRequest, CreateMemoryRequest } from '../types/memory';

export async function listToolMemories(
  toolId: string,
  memoryType?: string,
  limit = 50,
  offset = 0,
): Promise<WorkflowMemory[]> {
  const { data } = await apiClient.get(`/tools/${toolId}/memories`, {
    params: { memory_type: memoryType, limit, offset },
  });
  return data;
}

export async function createToolMemory(
  toolId: string,
  body: CreateMemoryRequest,
): Promise<WorkflowMemory> {
  const { data } = await apiClient.post(`/tools/${toolId}/memories`, body);
  return data;
}

export async function updateToolMemory(
  toolId: string,
  memoryId: string,
  body: UpdateMemoryRequest,
): Promise<WorkflowMemory> {
  const { data } = await apiClient.patch(
    `/tools/${toolId}/memories/${memoryId}`,
    body,
  );
  return data;
}

export async function deleteToolMemory(
  toolId: string,
  memoryId: string,
): Promise<void> {
  await apiClient.delete(`/tools/${toolId}/memories/${memoryId}`);
}
