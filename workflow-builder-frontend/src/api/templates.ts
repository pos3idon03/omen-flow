import apiClient from './client';
import type { DocumentTemplate, UpdateTemplateRequest } from '../types/template';

export async function listTemplates(category?: string): Promise<DocumentTemplate[]> {
  const params = category ? { category } : undefined;
  const { data } = await apiClient.get('/templates', { params });
  return data;
}

export async function getTemplate(id: string): Promise<DocumentTemplate> {
  const { data } = await apiClient.get(`/templates/${id}`);
  return data;
}

export async function uploadTemplate(
  file: File,
  name: string,
  category: string,
  description?: string,
  tags?: string[],
): Promise<DocumentTemplate> {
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
  req: UpdateTemplateRequest,
): Promise<DocumentTemplate> {
  const { data } = await apiClient.patch(`/templates/${id}`, req);
  return data;
}

export async function deleteTemplate(id: string): Promise<void> {
  await apiClient.delete(`/templates/${id}`);
}
