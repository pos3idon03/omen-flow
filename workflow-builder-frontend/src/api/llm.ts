import apiClient from './client';
import type {
  LLMConfigResponse,
  CreateLLMConfigRequest,
  UpdateLLMConfigRequest,
  TestLLMConnectionResponse,
  SampleImageResponse,
} from '../types/llm';

export async function listLLMConfigs(): Promise<LLMConfigResponse[]> {
  const { data } = await apiClient.get('/llm/configs');
  return data;
}

export async function createLLMConfig(
  req: CreateLLMConfigRequest
): Promise<LLMConfigResponse> {
  const { data } = await apiClient.post('/llm/configs', req);
  return data;
}

export async function updateLLMConfig(
  id: string,
  req: UpdateLLMConfigRequest
): Promise<LLMConfigResponse> {
  const { data } = await apiClient.put(`/llm/configs/${id}`, req);
  return data;
}

export async function deleteLLMConfig(id: string): Promise<void> {
  await apiClient.delete(`/llm/configs/${id}`);
}

export async function testLLMConnection(
  id: string
): Promise<TestLLMConnectionResponse> {
  const { data } = await apiClient.post(`/llm/configs/${id}/test`);
  return data;
}

/** Makes one image with the cheapest options. It costs money. */
export async function makeSampleImage(id: string): Promise<SampleImageResponse> {
  const { data } = await apiClient.post(`/llm/configs/${id}/sample`);
  return data;
}
