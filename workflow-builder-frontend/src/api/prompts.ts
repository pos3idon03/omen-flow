import apiClient from './client';
import type { Uses } from '../types/uses';
import type {
  PromptResponse,
  PromptListResponse,
  CreatePromptRequest,
  UpdatePromptRequest,
} from '../types/prompt';

export async function listPrompts(): Promise<PromptListResponse> {
  const { data } = await apiClient.get('/prompts');
  return data;
}

export async function getPrompt(id: string): Promise<PromptResponse> {
  const { data } = await apiClient.get(`/prompts/${id}`);
  return data;
}

export async function createPrompt(
  req: CreatePromptRequest,
): Promise<PromptResponse> {
  const { data } = await apiClient.post('/prompts', req);
  return data;
}

export async function updatePrompt(
  id: string,
  req: UpdatePromptRequest,
): Promise<PromptResponse> {
  const { data } = await apiClient.put(`/prompts/${id}`, req);
  return data;
}

export async function deletePrompt(id: string): Promise<void> {
  await apiClient.delete(`/prompts/${id}`);
}

/** The agents and steps of workflows that use it. */
export async function usesOfPrompt(id: string): Promise<Uses> {
  const { data } = await apiClient.get(`/prompts/${id}/uses`);
  return data;
}
