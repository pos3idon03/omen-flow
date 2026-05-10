import apiClient from './client';
import type {
  Department,
  DepartmentListResponse,
  CreateDepartmentRequest,
  UpdateDepartmentRequest,
} from '../types/department';

export async function listDepartments(): Promise<DepartmentListResponse> {
  const { data } = await apiClient.get('/departments');
  return data;
}

export async function getDepartment(id: string): Promise<Department> {
  const { data } = await apiClient.get(`/departments/${id}`);
  return data;
}

export async function createDepartment(
  req: CreateDepartmentRequest,
): Promise<Department> {
  const { data } = await apiClient.post('/departments', req);
  return data;
}

export async function updateDepartment(
  id: string,
  req: UpdateDepartmentRequest,
): Promise<Department> {
  const { data } = await apiClient.put(`/departments/${id}`, req);
  return data;
}

export async function deleteDepartment(id: string): Promise<void> {
  await apiClient.delete(`/departments/${id}`);
}
