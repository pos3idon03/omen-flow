import apiClient from './client';
import type { OfficeAgentsListResponse } from '../types/department';

export async function listOfficeAgents(): Promise<OfficeAgentsListResponse> {
  const { data } = await apiClient.get('/office/agents');
  return data;
}

export function getStatusStreamUrl(): string {
  const base = import.meta.env.VITE_API_URL || 'http://localhost:8000';
  return `${base}/office/status/stream`;
}
