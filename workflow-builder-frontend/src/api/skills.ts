import apiClient from './client';
import type { Uses } from '../types/uses';
import type {
  CreateSkillRequest,
  SkillDraft,
  SkillListResponse,
  SkillResponse,
  UpdateSkillRequest,
} from '../types/skill';

export async function listSkills(): Promise<SkillListResponse> {
  const { data } = await apiClient.get('/skills');
  return data;
}

export async function getSkill(id: string): Promise<SkillResponse> {
  const { data } = await apiClient.get(`/skills/${id}`);
  return data;
}

export async function createSkill(req: CreateSkillRequest): Promise<SkillResponse> {
  const { data } = await apiClient.post('/skills', req);
  return data;
}

/** A .zip, a .skill or a SKILL.md file. */
export async function uploadSkill(file: File): Promise<SkillResponse> {
  const form = new FormData();
  form.append('file', file);
  const { data } = await apiClient.post('/skills/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

/** A folder of a public GitHub repository. */
export async function importSkill(url: string): Promise<SkillResponse> {
  const { data } = await apiClient.post('/skills/import', { url });
  return data;
}

/** A skill drafted by the system model. It follows the rules of a skill and is not saved. */
export async function draftSkill(request: string, toolIds: string[]): Promise<SkillDraft> {
  const { data } = await apiClient.post('/skills/draft', { request, tool_ids: toolIds });
  return data;
}

export async function updateSkill(id: string, req: UpdateSkillRequest): Promise<SkillResponse> {
  const { data } = await apiClient.put(`/skills/${id}`, req);
  return data;
}

export async function deleteSkill(id: string): Promise<void> {
  await apiClient.delete(`/skills/${id}`);
}

/** Downloads the skill as a .zip that can be uploaded here or elsewhere. */
export async function exportSkill(id: string, name: string): Promise<void> {
  const { data } = await apiClient.get(`/skills/${id}/export`, { responseType: 'blob' });
  const url = URL.createObjectURL(data as Blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${name}.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/** The agents and steps of workflows that use it. */
export async function usesOfSkill(id: string): Promise<Uses> {
  const { data } = await apiClient.get(`/skills/${id}/uses`);
  return data;
}
