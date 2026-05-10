import apiClient from './client';

export interface OperationalRoleMember {
  id: string;
  role_id: string;
  user_id: string;
  username: string;
  email: string;
  created_at?: string;
}

export interface OperationalRole {
  id: string;
  name: string;
  description: string;
  members: OperationalRoleMember[];
  created_at?: string;
}

export async function listOperationalRoles(): Promise<OperationalRole[]> {
  const { data } = await apiClient.get('/operational-roles');
  return data.roles;
}

export async function createOperationalRole(
  name: string,
  description: string,
): Promise<OperationalRole> {
  const { data } = await apiClient.post('/operational-roles', { name, description });
  return data;
}

export async function deleteOperationalRole(roleId: string): Promise<void> {
  await apiClient.delete(`/operational-roles/${roleId}`);
}

export async function updateOperationalRole(
  roleId: string,
  updates: { name?: string; description?: string },
): Promise<OperationalRole> {
  const { data } = await apiClient.put(`/operational-roles/${roleId}`, updates);
  return data;
}

export async function addMember(
  roleId: string,
  userId: string,
  username: string,
  email: string,
): Promise<OperationalRoleMember> {
  const { data } = await apiClient.post(`/operational-roles/${roleId}/members`, {
    user_id: userId,
    username,
    email,
  });
  return data;
}

export async function removeMember(roleId: string, memberId: string): Promise<void> {
  await apiClient.delete(`/operational-roles/${roleId}/members/${memberId}`);
}

export async function removeUserFromAllRoles(userId: string): Promise<void> {
  await apiClient.delete(`/operational-roles/members/by-user/${userId}`);
}
