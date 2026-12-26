import apiClient from './client';
import type {
  VersionListResponse,
  VersionDetail,
  DiffResponse,
} from '../types/version';

export type EntityType = 'prompt' | 'tool' | 'agent' | 'skill';

function prefix(entityType: EntityType): string {
  return `/${entityType}s`;
}

export async function listVersions(
  entityType: EntityType,
  entityId: string,
  limit = 50,
): Promise<VersionListResponse> {
  const { data } = await apiClient.get(
    `${prefix(entityType)}/${entityId}/versions`,
    { params: { limit } },
  );
  return data;
}

export async function getVersion(
  entityType: EntityType,
  entityId: string,
  sha: string,
): Promise<VersionDetail> {
  const { data } = await apiClient.get(
    `${prefix(entityType)}/${entityId}/versions/${sha}`,
  );
  return data;
}

export async function getVersionDiff(
  entityType: EntityType,
  entityId: string,
  sha: string,
): Promise<DiffResponse> {
  const { data } = await apiClient.get(
    `${prefix(entityType)}/${entityId}/versions/${sha}/diff`,
  );
  return data;
}

export async function revertVersion(
  entityType: EntityType,
  entityId: string,
  sha: string,
  changeSummary = '',
): Promise<VersionDetail> {
  const { data } = await apiClient.post(
    `${prefix(entityType)}/${entityId}/versions/${sha}/revert`,
    { change_summary: changeSummary },
  );
  return data;
}
