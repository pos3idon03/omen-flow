import gatewayClient from './gatewayClient';
import type { PlatformRoleType, UserWithRole, WorkflowAccessLevel } from '../types/roles';

export type { UserWithRole };

export interface AdminUserSummary {
  id: string;
  username: string;
  email: string;
}

export interface PlatformRoleRow {
  id: string;
  user_id: string;
  username: string;
  email: string;
  role: PlatformRoleType;
}

export interface WorkflowRoleRow {
  id: string;
  user_id: string;
  username: string;
  email: string;
  workflow_id: string;
  workflow_name: string;
  access_level: WorkflowAccessLevel;
}

export async function listUsers(q?: string): Promise<AdminUserSummary[]> {
  const { data } = await gatewayClient.get<AdminUserSummary[]>('/admin/users', {
    params: q ? { q } : undefined,
  });
  return data;
}

export async function listPlatformRoles(): Promise<PlatformRoleRow[]> {
  const { data } = await gatewayClient.get<PlatformRoleRow[]>('/admin/platform-roles');
  return data;
}

export async function createPlatformRole(body: {
  user_id?: string;
  username?: string;
  role: PlatformRoleType;
}): Promise<PlatformRoleRow> {
  const { data } = await gatewayClient.post<PlatformRoleRow>('/admin/platform-roles', body);
  return data;
}

export async function updatePlatformRole(
  id: string,
  role: PlatformRoleType,
): Promise<PlatformRoleRow> {
  const { data } = await gatewayClient.patch<PlatformRoleRow>(`/admin/platform-roles/${id}`, {
    role,
  });
  return data;
}

export async function deletePlatformRole(id: string): Promise<void> {
  await gatewayClient.delete(`/admin/platform-roles/${id}`);
}

export async function listWorkflowRoles(): Promise<WorkflowRoleRow[]> {
  const { data } = await gatewayClient.get<WorkflowRoleRow[]>('/admin/workflow-roles');
  return data;
}

export async function createWorkflowRole(body: {
  user_id?: string;
  username?: string;
  workflow_id: string;
  workflow_name: string;
  access_level: WorkflowAccessLevel;
}): Promise<WorkflowRoleRow> {
  const { data } = await gatewayClient.post<WorkflowRoleRow>('/admin/workflow-roles', body);
  return data;
}

export async function updateWorkflowRole(
  id: string,
  body: { workflow_name?: string; access_level?: WorkflowAccessLevel },
): Promise<WorkflowRoleRow> {
  const { data } = await gatewayClient.patch<WorkflowRoleRow>(
    `/admin/workflow-roles/${id}`,
    body,
  );
  return data;
}

export async function deleteWorkflowRole(id: string): Promise<void> {
  await gatewayClient.delete(`/admin/workflow-roles/${id}`);
}

export async function createUser(body: {
  username: string;
  email: string;
}): Promise<AdminUserSummary> {
  const { data } = await gatewayClient.post<AdminUserSummary>('/admin/users', body);
  return data;
}

export async function deleteUser(userId: string): Promise<void> {
  await gatewayClient.delete(`/admin/users/${userId}`);
}

export async function resetPassword(userId: string): Promise<{ detail: string; email: string }> {
  const { data } = await gatewayClient.post<{ detail: string; email: string }>(
    `/admin/users/${userId}/reset-password`,
  );
  return data;
}

export async function resetMfa(userId: string): Promise<{ detail: string; email: string }> {
  const { data } = await gatewayClient.post<{ detail: string; email: string }>(
    `/admin/users/${userId}/reset-mfa`,
  );
  return data;
}

export async function listUsersWithRoles(): Promise<UserWithRole[]> {
  const { data } = await gatewayClient.get<UserWithRole[]>('/admin/users-with-roles');
  return data;
}

export async function syncWorkflowAccess(
  userId: string,
  workflows: { workflow_id: string; workflow_name: string }[],
): Promise<WorkflowRoleRow[]> {
  const { data } = await gatewayClient.put<WorkflowRoleRow[]>(
    `/admin/users/${userId}/workflow-access`,
    { workflows },
  );
  return data;
}
