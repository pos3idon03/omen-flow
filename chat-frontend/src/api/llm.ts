import apiClient from './client';
import type { LLMConfig } from '../types/workflow';

interface LLMConfigBackend {
  id: string;
  vendor_name: string;
  name: string;
  type: string;
  status: string;
  max_tokens: number;
  temperature: number;
  has_api_key: boolean;
  base_url?: string | null;
  notes?: string | null;
}

export async function listLLMConfigs(): Promise<LLMConfig[]> {
  const { data } = await apiClient.get<LLMConfigBackend[]>('/llm/configs');
  return data.map((cfg) => ({
    id: cfg.id,
    name: cfg.vendor_name,
    provider: cfg.vendor_name,
    model: cfg.name,
  }));
}
