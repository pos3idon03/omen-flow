import apiClient from './client';
import type { Artifact, ArtifactUses, PaletteRequest, UpdateArtifactRequest } from '../types/template';

export async function listTemplates(category?: string): Promise<Artifact[]> {
  const params = category ? { category } : undefined;
  const { data } = await apiClient.get('/templates', { params });
  return data;
}

export async function uploadTemplate(
  file: File,
  name: string,
  category: string,
  description?: string,
  tags?: string[],
): Promise<Artifact> {
  const form = new FormData();
  form.append('file', file);
  form.append('name', name);
  form.append('category', category);
  if (description) form.append('description', description);
  if (tags && tags.length > 0) form.append('tags', tags.join(','));

  const { data } = await apiClient.post('/templates/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}

export async function updateTemplate(
  id: string,
  req: UpdateArtifactRequest,
): Promise<Artifact> {
  const { data } = await apiClient.patch(`/templates/${id}`, req);
  return data;
}

export async function deleteTemplate(id: string): Promise<void> {
  await apiClient.delete(`/templates/${id}`);
}

export async function createPalette(req: PaletteRequest): Promise<Artifact> {
  const { data } = await apiClient.post('/templates/palettes', req);
  return data;
}

export async function usesOfTemplate(id: string): Promise<ArtifactUses> {
  const { data } = await apiClient.get(`/templates/${id}/uses`);
  return data;
}
