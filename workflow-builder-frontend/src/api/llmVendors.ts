import apiClient from './client';
import type {
  CreateLLMVendorRequest,
  LLMVendorResponse,
  Modality,
  ModelInfo,
  UpdateLLMVendorRequest,
} from '../types/llmVendors';

export async function listLLMVendors(): Promise<LLMVendorResponse[]> {
  const { data } = await apiClient.get('/llm/vendors');
  return data;
}

export async function getLLMVendor(id: string): Promise<LLMVendorResponse> {
  const { data } = await apiClient.get(`/llm/vendors/${id}`);
  return data;
}

export async function getModelInfo(vendorName: string, modality: Modality, modelName: string): Promise<ModelInfo> {
  const { data } = await apiClient.get('/llm/vendors/model-info', {
    params: { vendor_name: vendorName, modality, model_name: modelName },
  });
  return data;
}

export async function createLLMVendor(
  req: CreateLLMVendorRequest,
): Promise<LLMVendorResponse> {
  const { data } = await apiClient.post('/llm/vendors', req);
  return data;
}

export async function updateLLMVendor(
  id: string,
  req: UpdateLLMVendorRequest,
): Promise<LLMVendorResponse> {
  const { data } = await apiClient.put(`/llm/vendors/${id}`, req);
  return data;
}

export async function deleteLLMVendor(id: string): Promise<void> {
  await apiClient.delete(`/llm/vendors/${id}`);
}
