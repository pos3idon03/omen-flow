import apiClient from './client';

export interface ExportBundleRequest {
  workflow_ids: string[];
  agent_ids: string[];
  source_instance?: string;
}

export interface ExportedWorkflow {
  id: string;
  name: string;
  description: string;
  nodes: Record<string, unknown>[];
  edges: Record<string, unknown>[];
  state_config: Record<string, unknown>;
  memory_config: Record<string, unknown>;
  pii_guard_config: Record<string, unknown> | null;
}

export interface ExportedAgent {
  id: string;
  name: string;
  description: string;
  config: Record<string, unknown>;
}

export interface ExportBundleResponse {
  schema_version: string;
  exported_at: string;
  source_instance: string;
  workflows: ExportedWorkflow[];
  agents: ExportedAgent[];
}

export interface ImportWarning {
  entity_type: string;
  entity_name: string;
  field: string;
  message: string;
}

export interface ImportedEntityRef {
  original_id: string;
  new_id: string;
  name: string;
}

export interface ImportBundleResponse {
  workflows: ImportedEntityRef[];
  agents: ImportedEntityRef[];
  warnings: ImportWarning[];
}

export async function exportBundle(
  req: ExportBundleRequest,
): Promise<ExportBundleResponse> {
  const { data } = await apiClient.post('/exchange/export', req);
  return data;
}

export function downloadBundleAsFile(
  bundle: ExportBundleResponse,
  filename?: string,
): void {
  const json = JSON.stringify(bundle, null, 2);
  const blob = new Blob([json], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename || `omen-flow-export-${new Date().toISOString().slice(0, 10)}.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export async function importBundle(file: File): Promise<ImportBundleResponse> {
  const form = new FormData();
  form.append('file', file);
  const { data } = await apiClient.post('/exchange/import', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return data;
}
